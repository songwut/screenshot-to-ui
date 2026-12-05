"""Deterministic pre-matching between candidates and existing component IDs.

Runs before the LLM to reduce the number of ambiguous cases sent to the model.
Candidates from OpenCV (cv_*), OCR (ocr_*), and segmentation (seg_*) are
matched against existing component IDs from the decomposition.

Matching uses IoU, center distance, area/aspect ratio, and hierarchy information.
Results are classified as:
  - **matched**: clear match above threshold → Python assigns directly
  - **rejected**: clear non-match → skip LLM
  - **ambiguous**: needs LLM judgment
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from screenshot_to_ui.engine.calculator import (
    Bounds,
    candidate_similarity,
    center_distance,
    compute_iou,
)
from screenshot_to_ui.imaging.detector import CVCandidate
from screenshot_to_ui.providers.ocr.base import OCRText


@dataclass(frozen=True, slots=True)
class MatchResult:
    """A single match decision."""

    component_id: str
    candidate_id: str
    category: str  # "matched", "rejected", "ambiguous"
    reasons: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MatchingReport:
    """All matching results for a refinement run."""

    matched: list[MatchResult] = field(default_factory=list)
    rejected: list[MatchResult] = field(default_factory=list)
    ambiguous: list[MatchResult] = field(default_factory=list)

    @property
    def all(self) -> list[MatchResult]:
        return self.matched + self.rejected + self.ambiguous


def match_candidates_to_components(
    components: list[dict],
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    canvas_width: int,
    canvas_height: int,
    scale_factor: float = 1.0,
    text_iou_threshold: float = 0.5,
    container_iou_threshold: float = 0.7,
) -> MatchingReport:
    """Pre-match all candidates against existing components.

    Args:
        components: Parsed decomposition.json components (raw dicts).
        cv_candidates: OpenCV-detected visual regions.
        ocr_texts: OCR-detected text regions.
        canvas_width, canvas_height: Original image dimensions.
        scale_factor: If image was resized (1.0 = original).
        text_iou_threshold: IoU threshold for text matches.
        container_iou_threshold: IoU threshold for container matches.

    Returns a MatchingReport with matched/rejected/ambiguous classifications.
    """
    report = MatchingReport()

    # Build component bounds lookup.
    by_id: dict[str, dict] = {}
    for comp in components:
        comp_id = comp.get("id")
        if isinstance(comp_id, str):
            layout = comp.get("source_layout_bounds")
            if layout is not None:
                box = Bounds.from_list(layout if isinstance(layout, list) else [layout.get("x",0), layout.get("y",0), layout.get("width",0), layout.get("height",0)])
                by_id[comp_id] = {
                    "id": comp_id,
                    "bounds": box,
                    "type": comp.get("type", ""),
                    "parent_id": comp.get("parent_id"),
                    "children": comp.get("children", []),
                }

    # --- Match CV candidates ---
    for cv in cv_candidates:
        best_match: MatchResult | None = None
        best_score = -1.0

        for comp_id, comp_info in by_id.items():
            comp_box = comp_info["bounds"]
            sim = candidate_similarity(comp_box, cv)
            iou = sim["iou"]
            center_norm = sim["center_dist_normalised"]
            area_ratio = sim["area_ratio"]
            aspect_diff = sim["aspect_diff"]

            # Weighted score.
            score = iou * 0.4 + (1 - min(center_norm, 1.0)) * 0.2 + area_ratio * 0.2 + (1 - min(aspect_diff, 2.0) / 2.0) * 0.2

            if score > best_score:
                best_score = score
                best_match = MatchResult(
                    component_id=comp_id,
                    candidate_id=cv.candidate_id,
                    category="ambiguous",  # default
                    reasons=[f"IoU={iou:.3f}, center_norm={center_norm:.3f}, area_ratio={area_ratio:.3f}"],
                    scores=sim,
                )

        if best_match is None:
            continue

        # Classify.
        iou_val = best_match.scores.get("iou", 0)
        if cv.label == "text_block" and iou_val >= text_iou_threshold:
            best_match = dataclasses.replace(best_match, category="matched")
        elif iou_val < 0.2:
            best_match = dataclasses.replace(best_match, category="rejected")
            best_match = dataclasses.replace(best_match, reasons=best_match.reasons + [f"IoU={iou_val:.3f} below rejection threshold"])

        _classify_by_hierarchy(best_match, by_id)
        _append_result(report, best_match)

    # --- Match OCR texts (as regions) ---
    for idx, ocr in enumerate(ocr_texts):
        ocr_box = Bounds(ocr.x, ocr.y, ocr.width, ocr.height)
        best_match: MatchResult | None = None
        best_score = -1.0

        for comp_id, comp_info in by_id.items():
            comp_box = comp_info["bounds"]
            iou = compute_iou(ocr_box, comp_box)
            center_norm = center_distance(ocr_box, comp_box) / max(comp_box.width, comp_box.height)
            area_ratio = min(ocr_box.area, comp_box.area) / max(ocr_box.area, comp_box.area)

            score = iou * 0.4 + (1 - min(center_norm, 1.0)) * 0.2 + area_ratio * 0.2

            if score > best_score:
                best_score = score
                best_match = MatchResult(
                    component_id=comp_id,
                    candidate_id=f"ocr_{idx + 1:03d}",
                    category="ambiguous",
                    reasons=[f"IoU={iou:.3f}, center_norm={center_norm:.3f}, area_ratio={area_ratio:.3f}"],
                    scores={"iou": iou, "center_dist_normalised": center_norm, "area_ratio": area_ratio},
                )

        if best_match is None:
            continue

        iou_val = best_match.scores.get("iou", 0)
        if iou_val >= text_iou_threshold:
            best_match = dataclasses.replace(best_match, category="matched")
        elif iou_val < 0.15:
            best_match = dataclasses.replace(best_match, category="rejected")

        _classify_by_hierarchy(best_match, by_id)
        _append_result(report, best_match)

    return report


def get_all_candidates_for_llm(
    components: list[dict],
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    canvas_width: int,
    canvas_height: int,
) -> tuple[list[dict], list[dict]]:
    """Return ALL components and ALL candidates for LLM grouping.

    Unlike match_candidates_to_components which filters by IoU threshold,
    this returns every component and every candidate so the LLM can
    group CV boxes into logical components (many-to-one).
    """
    # Build component list with bounds.
    comp_list = []
    for comp in components:
        comp_id = comp.get("id")
        layout = comp.get("source_layout_bounds")
        if layout is not None:
            box = Bounds.from_list(layout if isinstance(layout, list) else [layout.get("x",0), layout.get("y",0), layout.get("width",0), layout.get("height",0)])
            comp_list.append({
                "id": comp_id,
                "type": comp.get("type", ""),
                "source_layout_bounds": [box.x, box.y, box.width, box.height],
                "parent_id": comp.get("parent_id"),
                "children": comp.get("children", []),
            })

    # Build candidate list with coordinates.
    cv_list = []
    for cv in cv_candidates:
        cv_list.append({
            "id": cv.candidate_id,
            "label": cv.label,
            "x": round(cv.x, 2),
            "y": round(cv.y, 2),
            "width": round(cv.width, 2),
            "height": round(cv.height, 2),
            "area": round(cv.area, 2),
            "aspect_ratio": round(cv.aspect_ratio, 2),
            "confidence": round(cv.confidence, 2),
            "dominant_color": cv.dominant_fill_color,
        })

    ocr_list = []
    for idx, ocr in enumerate(ocr_texts):
        ocr_list.append({
            "id": f"ocr_{idx + 1:03d}",
            "text": ocr.text[:50],
            "x": round(ocr.x, 2),
            "y": round(ocr.y, 2),
            "width": round(ocr.width, 2),
            "height": round(ocr.height, 2),
            "confidence": round(ocr.confidence, 2),
        })

    return comp_list, cv_list, ocr_list


def _classify_by_hierarchy(result: MatchResult, by_id: dict[str, dict]) -> MatchResult:
    """Refine classification based on parent/child hierarchy."""
    if result.category != "ambiguous":
        return result

    comp_info = by_id.get(result.component_id)
    if not comp_info:
        return result

    # Note hierarchy info in reasons.
    parent_id = comp_info.get("parent_id")
    if parent_id:
        return dataclasses.replace(result, reasons=result.reasons + [f"hierarchy: child of {parent_id}"])
    return result


def _append_result(report: MatchingReport, result: MatchResult) -> None:
    if result.category == "matched":
        report.matched.append(result)
    elif result.category == "rejected":
        report.rejected.append(result)
    else:
        report.ambiguous.append(result)
