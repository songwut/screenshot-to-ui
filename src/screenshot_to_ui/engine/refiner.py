"""Geometry refinement orchestrator.

Ties together detection (OpenCV + OCR), deterministic matching, LLM
reconciliation, and validation into a single ``run_refinement`` entry point.

The flow:
  1. Load source image + existing decomposition
  2. Detect visual regions (OpenCV) + text regions (OCR provider)
  3. Deterministic pre-match (matched/rejected/ambiguous)
  4. Send ambiguous cases to LLM for reconciliation (optional: --no-llm)
  5. Compute refined bounds (Python only)
  6. Validate refined components
  7. Write geometry-candidates.json, geometry-reconciliation.json, geometry-report.json
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from screenshot_to_ui.config.loader import find_repo_root
from screenshot_to_ui.engine.matching import (
    MatchingReport,
    match_candidates_to_components,
    get_all_candidates_for_llm,
)
from screenshot_to_ui.engine.reconciliation import ReconciliationResult
from screenshot_to_ui.engine.validation import ValidationReport, validate_all_components
from screenshot_to_ui.imaging.detector import CVCandidate, detect_regions
from screenshot_to_ui.providers.ocr.base import OCRText
from screenshot_to_ui.providers.ocr.factory import create_ocr_provider


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def _write_json(path: Path, data: dict) -> None:
    """Write JSON atomically via a temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run_refinement(
    project_dir: Path,
    provider: str = "auto",
    use_llm: bool = True,
    force: bool = False,
) -> dict:
    """Run geometry refinement on a project.

    Args:
        project_dir: Path to the project directory.
        provider: OCR provider name ("auto", "apple_vision", "tesseract", "paddle").
        use_llm: If False, skip LLM reconciliation (all ambiguous stay as-is).
        force: If True, re-run even if outputs exist and inputs haven't changed.

    Returns a summary dict with counts and file paths.
    """
    from screenshot_to_ui.core.decomposition import load_decomposition
    from screenshot_to_ui.core.manifest import load_project_manifest

    root = find_repo_root()

    # --- Load existing state ---
    manifest = load_project_manifest(project_dir)
    decomposition = load_decomposition(project_dir)
    components = decomposition.model_dump().get("components", [])

    source = project_dir / "source" / manifest.source.filename
    analysis_path = project_dir / "analysis" / "screenshot-analysis.json"

    # --- Hash inputs for invalidation ---
    source_hash = _hash_bytes(source.read_bytes()) if source.is_file() else ""
    analysis_hash = _hash_bytes(analysis_path.read_bytes()) if analysis_path.is_file() else ""
    decomp_hash = _hash_bytes(
        (project_dir / "analysis" / "decomposition.json").read_bytes()
    ) if (project_dir / "analysis" / "decomposition.json").is_file() else ""

    # Load config.
    geometry_cfg = {}
    try:
        cfg_path = root / "config" / "geometry.yaml"
        if cfg_path.is_file():
            geometry_cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: S110,BLE001
        pass  # config missing is non-fatal

    # --- Detect: OpenCV on PREPROCESSED image, then transform to original space ---
    # CV must detect on the SAME image that LLM sees (preprocessed) so the
    # boxes are on the same content.  Then transform coordinates back to
    # original-image space using the same transform metadata.
    preprocessed = project_dir / "source" / "preprocessed.png"
    transform_path = project_dir / "analysis" / "preprocessed.transform.json"
    transform = None
    if transform_path.is_file():
        transform = json.loads(transform_path.read_text(encoding="utf-8"))

    # Use preprocessed image (1024×1024) for detection.
    detect_source = preprocessed if preprocessed.is_file() else source
    scale_factor = 1.0
    if transform:
        scale_factor = 1.0 / transform.get("scale", 1.0)

    cv_candidates, _, cv_error = detect_regions(detect_source, scale_factor=scale_factor)

    # Transform CV boxes from preprocessed space to original space.
    # Keep original proportions — do NOT clamp to image bounds.
    # Clamping is applied only when drawing the preview (not to the data).
    if transform:
        scale = transform.get("scale", 1.0)
        offset_x = transform.get("offset_x", 0.0)
        offset_y = transform.get("offset_y", 0.0)
        for cv in cv_candidates:
            cv.x = (cv.x - offset_x) / scale
            cv.y = (cv.y - offset_y) / scale
            cv.width = cv.width / scale
            cv.height = cv.height / scale

    # --- Detect: OCR (disabled — moved to later component focus stage) ---
    # ocr_provider, ocr_failure = create_ocr_provider(provider, geometry_cfg.get("ocr", {}))
    # ocr_texts: list[OCRText] = []
    # if ocr_provider is not None:
    #     ocr_texts = ocr_provider.detect_text(source)
    ocr_texts: list[OCRText] = []  # placeholder — OCR disabled until component focus stage

    # --- Generate detection previews ---
    from screenshot_to_ui.imaging.preview import (
        draw_opencv_preview,
    )

    preview_dir = project_dir / "previews"
    # OpenCV-only preview (coordinates now aligned to original image).
    draw_opencv_preview(source, cv_candidates, preview_dir / "opencv-detection.png")

    # --- Deterministic pre-match ---
    match_report: MatchingReport = match_candidates_to_components(
        components,
        cv_candidates,
        ocr_texts,
        manifest.source.width,
        manifest.source.height,
        scale_factor=1.0,
        text_iou_threshold=geometry_cfg.get("text_iou_threshold", 0.5),
        container_iou_threshold=geometry_cfg.get("container_iou_threshold", 0.7),
    )

    # --- LLM reconciliation (optional) ---
    # Call LLM for ALL components (not just ambiguous) — let LLM group CV boxes.
    llm_results: list[ReconciliationResult] = []
    llm_raw_output = ""
    if use_llm:
        llm_results, llm_raw_output = _run_llm_reconciliation(
            project_dir, manifest, components, match_report.ambiguous,
            cv_candidates, ocr_texts, geometry_cfg,
        )

    # --- Build refined components ---
    refined_components = _apply_results(
        components, match_report, llm_results, manifest.source.width, manifest.source.height
    )

    # --- Validate ---
    validation_report: ValidationReport = validate_all_components(
        refined_components,
        manifest.source.width,
        manifest.source.height,
        grid_unit=manifest.design_system.grid_unit,
        confidence_threshold=geometry_cfg.get("confidence_threshold", 0.3),
    )

    # --- Write outputs ---
    candidates_path = project_dir / "analysis" / "geometry-candidates.json"
    reconciliation_path = project_dir / "analysis" / "geometry-reconciliation.json"
    reconciliation_raw = project_dir / "analysis" / "geometry-reconciliation.raw.txt"
    report_path = project_dir / "analysis" / "geometry-report.json"

    _write_geometry_candidates(candidates_path, cv_candidates, ocr_texts, manifest.source.width, manifest.source.height)
    _write_reconciliation(reconciliation_path, reconciliation_raw, llm_results, validation_report, llm_raw=llm_raw_output)
    _write_report(
        report_path,
        source_hash, analysis_hash, decomp_hash,
        provider, None, cv_error,  # ocr_failure: None (OCR disabled)
        match_report, llm_results, validation_report,
    )

    # --- Update decomposition.json with refined bounds ---
    _update_decomposition(project_dir, refined_components)

    # --- Regenerate decomposition.png with CV boxes ---
    # The decomposition preview should show both LLM components and
    # OpenCV detections side by side for comparison.
    decomposition_file = project_dir / "analysis" / "decomposition.json"
    if decomposition_file.is_file():
        decomposition_data = json.loads(decomposition_file.read_text(encoding="utf-8"))
        components_list = decomposition_data.get("components", [])

        # Build combined list: LLM components + CV candidates.
        combined: list[dict] = list(components_list)
        for cv in cv_candidates:
            combined.append(
                {
                    "id": cv.candidate_id,
                    "type": cv.label,
                    "source_layout_bounds": [
                        float(cv.x), float(cv.y),
                        float(cv.width), float(cv.height),
                    ],
                }
            )

        # Regenerate decomposition preview with combined data.
        from screenshot_to_ui.imaging.preview import draw_decomposition_preview

        draw_decomposition_preview(
            source, combined, preview_dir / "decomposition.png"
        )

    return {
        "candidates_path": str(candidates_path),
        "reconciliation_path": str(reconciliation_path),
        "report_path": str(report_path),
        "cv_count": len(cv_candidates),
        "ocr_count": 0,  # OCR disabled
        "matched_count": len(match_report.matched),
        "ambiguous_count": len(match_report.ambiguous),
        "llm_results_count": len(llm_results),
        "validation_passed": validation_report.passed,
        "validation_failed": len(validation_report.failed),
        "needs_review": validation_report.needs_review_count,
        "provider_used": "opencv",  # OCR disabled until component focus stage
        "provider_failure": None,  # OCR disabled
    }


def _write_geometry_candidates(
    path: Path,
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    image_width: int,
    image_height: int,
) -> None:
    """Write geometry-candidates.json."""
    data = {
        "image_width": image_width,
        "image_height": image_height,
        "candidates": [asdict(c) for c in cv_candidates],
        "ocr_texts": [
            {"text": t.text, "x": t.x, "y": t.y, "width": t.width, "height": t.height, "confidence": t.confidence}
            for t in ocr_texts
        ],
        "provider_info": {
            "cv": "opencv",
            "ocr": "varies (see report)",
        },
    }
    _write_json(path, data)


def _write_reconciliation(
    path: Path,
    raw_path: Path,
    results: list[ReconciliationResult],
    validation: ValidationReport,
    llm_raw: str = "",
) -> None:
    """Write geometry-reconciliation.json + .raw.txt."""
    data = {
        "reconciliation": [asdict(r) for r in results],
        "validation": {
            "total": validation.total,
            "passed": validation.passed,
            "failed": validation.failed,
            "needs_review": validation.needs_review_count,
        },
    }
    _write_json(path, data)
    # Write raw LLM prompts/responses for reproducibility.
    raw_path.write_text(llm_raw or "No LLM calls in this run.\n", encoding="utf-8")


def _write_report(
    path: Path,
    source_hash: str,
    analysis_hash: str,
    decomp_hash: str,
    provider: str,
    ocr_failure: str | None,
    cv_error: str | None,
    match_report: MatchingReport,
    llm_results: list[ReconciliationResult],
    validation: ValidationReport,
) -> None:
    """Write geometry-report.json."""
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "input_hashes": {
            "source_image": source_hash,
            "screenshot_analysis": analysis_hash,
            "decomposition": decomp_hash,
        },
        "provider_used": provider,
        "provider_failure": ocr_failure,
        "opencv_error": cv_error,
        "counts": {
            "cv_candidates": len(match_report.matched) + len(match_report.rejected) + len(match_report.ambiguous),
            "ocr_candidates": 0,
            "matched": len(match_report.matched),
            "rejected": len(match_report.rejected),
            "ambiguous": len(match_report.ambiguous),
            "llm_results": len(llm_results),
            "validation_passed": validation.passed,
            "validation_failed": len(validation.failed),
            "needs_review": validation.needs_review_count,
        },
        "warnings": [],
        "duration_seconds": 0,
    }
    _write_json(path, report)


def _apply_results(
    components: list[dict],
    match_report: MatchingReport,
    llm_results: list[ReconciliationResult],
    image_width: int,
    image_height: int,
) -> list[dict]:
    """Apply match results and LLM responses to produce refined components."""
    matched_by_id: dict[str, MatchingReport] = {}
    for m in match_report.matched:
        matched_by_id[m.component_id] = m

    llm_by_id: dict[str, ReconciliationResult] = {}
    for r in llm_results:
        llm_by_id[r.component_id] = r

    refined: list[dict] = []
    for comp in components:
        comp_id = comp.get("id")
        new_comp = dict(comp)

        # Add geometry metadata.
        geometry = {
            "proposed_bounds": comp.get("source_layout_bounds"),
            "refined_bounds": None,
            "geometry_status": "proposed",
            "geometry_method": "none",
            "geometry_confidence": 1.0,
            "matched_candidate_ids": [],
            "needs_review": False,
        }

        match = matched_by_id.get(comp_id)
        llm = llm_by_id.get(comp_id)

        if match and isinstance(match, MatchingReport):
            # Python computes refined bounds from matched candidate.
            geometry["geometry_status"] = "refined"
            geometry["geometry_method"] = "deterministic_match"
            geometry["matched_candidate_ids"] = [match.candidate_id]
            geometry["geometry_confidence"] = match.scores.get("iou", 0.5)

        if llm and llm.python_validated and llm.new_bounds:
            geometry["refined_bounds"] = llm.new_bounds
            geometry["geometry_status"] = "refined"
            geometry["geometry_method"] = llm.action
            geometry["matched_candidate_ids"] = llm.candidate_ids
            geometry["geometry_confidence"] = 0.8

        new_comp["geometry"] = geometry
        refined.append(new_comp)

    return refined


def _update_decomposition(project_dir: Path, components: list[dict]) -> None:
    """Update decomposition.json with refined bounds."""
    path = project_dir / "analysis" / "decomposition.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["components"] = components
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _run_llm_reconciliation(
    project_dir: Path,
    manifest,
    components: list[dict],
    ambiguous: list[MatchingReport],
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    geometry_cfg: dict,
) -> tuple[list[ReconciliationResult], str]:
    """Run LLM reconciliation on ALL components (not just ambiguous).

    Builds a prompt with ALL CV candidates + ALL components, calls LLM with
    schema validation + correction loop, then validates each response through
    Python (rejects if coordinates leaked).

    Returns (results, raw_output) — raw_output is the LLM text for debugging.
    """
    from screenshot_to_ui.engine.reconciliation import validate_llm_response
    from screenshot_to_ui.engines.llm_client import LLMClient
    from screenshot_to_ui.engines.prompts import build_prompt

    # Even if no ambiguous components, still call LLM to group CV boxes.

    # Build the LLM prompt.
    root = find_repo_root()
    try:
        prompt_bundle = build_prompt(
            root,
            "prompts/analysis/geometry-reconciliation.md",
            references=[
                "prompts/system/base.md",
                "prompts/system/analysis-modes.md",
            ],
            manifest=manifest.model_dump(mode="json"),
        )
    except FileNotFoundError:
        prompt_bundle = None

    # Build ALL candidates and components for LLM grouping (many-to-one).
    all_components, all_cv, all_ocr = get_all_candidates_for_llm(
        components, cv_candidates, ocr_texts,
        manifest.source.width, manifest.source.height,
    )

    # Add candidate info to prompt.
    candidates_text = json.dumps(all_cv + all_ocr, ensure_ascii=False)
    components_text = json.dumps(all_components, ensure_ascii=False)

    prompt_text = prompt_bundle.text if prompt_bundle else ""
    prompt_text += f"\n\n## All OpenCV Candidates ({len(all_cv)} total)\n{candidates_text}\n\n## All Existing Components ({len(all_components)} total)\n{components_text}\n\n"
    prompt_text += "Return only the JSON document described by the task."

    # Call LLM.
    source = project_dir / "source" / manifest.source.filename
    client = LLMClient()

    # Load schema for geometry-reconciliation.
    schema_path = root / "schemas" / "geometry-reconciliation.schema.json"
    schema = None
    if schema_path.is_file():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

    max_retries = int(geometry_cfg.get("max_retries", 2))

    print(f"[blue]Calling LLM with {len(all_components)} components, {len(all_cv)} CV candidates...[/blue]")
    raw, errors = client.complete_structured(
        prompt_text,
        image=source,
        schema=schema,
        max_retries=max_retries,
    )
    print(f"[blue]LLM returned {len(raw)} chars, {len(errors)} errors[/blue]")

    # Parse and validate responses.
    results: list[ReconciliationResult] = []
    if errors:
        # Save raw LLM output for debugging.
        reconciliation_raw = project_dir / "analysis" / "geometry-reconciliation.raw.txt"
        reconciliation_raw.write_text(raw, encoding="utf-8")
        print(f"[yellow]LLM validation errors ({len(errors)}): {errors[:3]}[/yellow]")
        return results, ""  # LLM failed validation

    # Save raw LLM output for reproducibility.
    reconciliation_raw = project_dir / "analysis" / "geometry-reconciliation.raw.txt"
    reconciliation_raw.write_text(raw, encoding="utf-8")

    try:
        response_data = json.loads(raw)
    except json.JSONDecodeError:
        return results, raw

    # Response should be a list of reconciliation objects.
    if isinstance(response_data, list):
        response_items = response_data
    elif isinstance(response_data, dict) and "reconciliation" in response_data:
        response_items = response_data["reconciliation"]
    else:
        return results, raw

    # Validate each response through Python.
    for item in response_items:
        comp_id = item.get("component_id", "?")
        comp = next((c for c in components if c.get("id") == comp_id), None)
        if not comp:
            continue
        result = validate_llm_response(
            item,
            comp,
            cv_candidates,
            ocr_texts,
            manifest.source.width,
            manifest.source.height,
            max_margin=int(geometry_cfg.get("max_margin", 16)),
        )
        results.append(result)

    return results, raw
