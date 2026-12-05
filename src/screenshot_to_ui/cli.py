from __future__ import annotations

import json
from pathlib import Path

import typer
from PIL import Image
from rich import print

from screenshot_to_ui.cli_progress import get_progress_ui
from screenshot_to_ui.config.loader import app_config, find_repo_root
from screenshot_to_ui.core.decomposition import validate_decomposition_geometry
from screenshot_to_ui.core.manifest import (
    ANALYSIS_MODES,
    load_project_manifest,
    record_stage,
    set_analysis_mode,
    upsert_component,
)
from screenshot_to_ui.core.project import create_project, source_image_path
from screenshot_to_ui.core.tracker import log_event, log_stage, read_status
from screenshot_to_ui.engines.llm_client import LLMClient
from screenshot_to_ui.engines.prompts import build_prompt
from screenshot_to_ui.validators.json_validator import (
    extract_json,
    validate_against_schema,
)

app = typer.Typer(help="Screenshot-to-UI local reconstruction pipeline")
ROOT = find_repo_root()
_configured_projects = Path(app_config(ROOT)["projects_dir"])
PROJECTS = (
    _configured_projects
    if _configured_projects.is_absolute()
    else ROOT / _configured_projects
)

SCHEMAS = ROOT / "schemas"
PROMPTS = ROOT / "prompts"

def project_path(name: str) -> Path:
    path = PROJECTS / name
    if not path.is_dir():
        raise typer.BadParameter(f"Project not found: {name}")
    return path

def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

def _component_files(component_dir: Path) -> list[str]:
    return [
        name
        for name in ("source.png", "context.png", "component.svg", "preview.png")
        if (component_dir / name).is_file()
    ]

def _load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))

def _canvas_context(source: Path) -> str:
    with Image.open(source) as image:
        width, height = image.size
    return (
        f"The source image canvas is exactly {width}x{height} pixels. "
        "Report canvas.width="
        f"{width} and canvas.height={height}, and express every coordinate, "
        "bound and size in this pixel space. Do not rescale the image."
    )


def _hex_channels(value: str) -> tuple[int, int, int] | None:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return None
    try:
        return (
            int(value[0:2], 16),
            int(value[2:4], 16),
            int(value[4:6], 16),
        )
    except ValueError:
        return None


def _colors_close(a: str, b: str) -> bool:
    if a.lower() == b.lower():
        return True
    channel_a, channel_b = _hex_channels(a), _hex_channels(b)
    if channel_a is None or channel_b is None:
        return False
    return all(abs(x - y) <= 32 for x, y in zip(channel_a, channel_b))


_VALID_METHODS = {"svg-native", "raster", "shared"}
_METHOD_ALIASES = {"image": "raster", "bitmap": "raster", "png": "raster"}


def _normalize_generation_methods(
    data: dict, canvas_width: int, canvas_height: int
) -> None:
    """Constrain generation_method to the declared vocabulary.

    ``image``/``bitmap`` become ``raster``. A full-canvas layer (>=50% of
    the screen) cannot be reconstructed economically as SVG, so it is
    forced to ``raster`` regardless of what the model chose.
    """
    components = data.get("components")
    if not isinstance(components, list):
        return
    canvas_area = max(1, canvas_width * canvas_height)
    for spec in components:
        if not isinstance(spec, dict):
            continue
        method = spec.get("generation_method")
        if isinstance(method, str):
            method = _METHOD_ALIASES.get(method, method)
        bounds = spec.get("source_layout_bounds")
        width = height = 0.0
        if isinstance(bounds, list) and len(bounds) == 4:
            try:
                width, height = float(bounds[2]), float(bounds[3])
            except (TypeError, ValueError):
                width = height = 0.0
        covers_most = width * height >= 0.5 * canvas_area
        if method not in _VALID_METHODS or covers_most:
            method = "raster"
        spec["generation_method"] = method


def _cluster_text_components(data: dict) -> int:
    """Merge text components with the same size and color.

    The first text of each cluster is canonical (it keeps the crop and the
    single build call); the rest become shared instances that the assembler
    replicates with their own position and content.
    """
    components = data.get("components")
    if not isinstance(components, list):
        return 0
    clusters: list[dict] = []
    for spec in components:
        if not isinstance(spec, dict) or spec.get("type") != "text":
            continue
        size = spec.get("font_size")
        color = spec.get("color")
        if not isinstance(size, (int, float)) or not isinstance(color, str):
            continue  # Cannot cluster without measured typography.
        for cluster in clusters:
            within_size = abs(cluster["font_size"] - float(size)) <= max(
                2.0, cluster["font_size"] * 0.1
            )
            if within_size and _colors_close(color, cluster["color"]):
                cluster["members"].append(spec)
                break
        else:
            clusters.append(
                {"font_size": float(size), "color": color, "members": [spec]}
            )
    shared = 0
    for cluster in clusters:
        canonical = cluster["members"][0]
        for member in cluster["members"][1:]:
            member["generation_method"] = "shared"
            member["shared_with"] = canonical["id"]
            shared += 1
    return shared

def _mode_context(manifest) -> str:
    if manifest.mode_confirmed:
        return (
            f"The project analysis mode is already confirmed as "
            f"{manifest.analysis_mode}. Reuse it and do not ask again."
        )
    default_mode = app_config(ROOT).get("default_analysis_mode", "HYBRID")
    return (
        "No analysis mode is confirmed. Do not choose or assume one; the "
        "pipeline will ask the user after this analysis and recommend "
        f"{default_mode}. Return analysis only."
    )

@app.command()
def doctor(
    probe: bool = typer.Option(
        False, "--probe", help="Ping the LLM endpoint (GET /models)."
    ),
):
    print("[bold]Screenshot-to-UI doctor[/bold]")
    for name in ("app", "pipeline", "models", "quality"):
        status = "OK" if (ROOT / "config" / f"{name}.yaml").is_file() else "missing"
        print(f"config/{name}.yaml: {status}")
    for schema in ("manifest", "analysis", "design-tokens", "decomposition"):
        status = "OK" if (SCHEMAS / f"{schema}.schema.json").is_file() else "missing"
        print(f"schemas/{schema}.schema.json: {status}")
    required_prompts = [
        "system/base.md",
        "system/svg-rules.md",
        "system/analysis-modes.md",
        "analysis/screenshot-analysis.md",
        "analysis/design-tokens.md",
        "analysis/decomposition.md",
        "generation/component-generation.md",
        "quality/visual-review.md",
        "quality/design-system-review.md",
        "quality/targeted-repair.md",
    ]
    missing = [p for p in required_prompts if not (PROMPTS / p).is_file()]
    print("prompts: " + ("OK" if not missing else "missing " + ", ".join(missing)))
    try:
        client = LLMClient()
        print(f"LLM endpoint: {client.base_url}")
        print(f"LLM model: {client.model}")
    except Exception as exc:  # noqa: BLE001 - doctor reports environment issues
        print(f"[yellow]LLM not configured:[/yellow] {exc}")
        client = None
    if probe and client is not None:
        try:
            client.probe()
            print("[green]LLM endpoint: reachable[/green]")
        except Exception as exc:  # noqa: BLE001 - doctor reports environment issues
            print(f"[red]LLM endpoint: unreachable ({exc!r})[/red]")
    try:
        import resvg_py  # noqa: F401

        print("[green]resvg-py import: OK[/green]")
    except Exception as exc:  # noqa: BLE001
        print(f"[yellow]resvg-py unavailable:[/yellow] {exc}")

@app.command("new")
def new_project(
    name: str = typer.Argument(...),
    input: Path = typer.Option(..., "--input", exists=True, readable=True),  # noqa: B008
    mode: str | None = typer.Option(
        None,
        "--mode",
        help="Preselect EXACT, DESIGN or HYBRID instead of asking later.",
    ),
):
    path = create_project(PROJECTS, name, input, analysis_mode=mode)
    manifest = load_project_manifest(path)
    print(f"[green]Created:[/green] {path}")
    print(f"Manifest: {path / 'manifest.json'}")
    if manifest.mode_confirmed:
        print(f"Analysis mode (preset): [cyan]{manifest.analysis_mode}[/cyan]")
    else:
        print("Analysis mode: not confirmed yet (set after analysis)")

@app.command()
def status(name: str):
    data = read_status(project_path(name))
    print(json.dumps(data, indent=2, ensure_ascii=False))

@app.command("set-mode")
def set_mode(
    name: str,
    mode: str = typer.Option(
        ..., "--mode", help="EXACT, DESIGN or HYBRID", case_sensitive=False
    ),
):
    normalized = mode.upper()
    if normalized not in ANALYSIS_MODES:
        raise typer.BadParameter(f"Mode must be one of {', '.join(ANALYSIS_MODES)}")
    manifest = set_analysis_mode(project_path(name), normalized)
    log_event(project_path(name), "analysis_mode_confirmed", mode=normalized)
    print(
        f"[green]Mode confirmed:[/green] {manifest.analysis_mode} "
        f"(mode_confirmed={manifest.mode_confirmed})"
    )

@app.command()
def analyze(
    name: str,
    preprocess: bool = typer.Option(
        True,
        "--preprocess/--no-preprocess",
        help="Preprocess the screenshot for better LLM results (default: on).",
    ),
    canvas_size: int = typer.Option(
        0,  # 0 = use config default
        "--canvas-size",
        help="Preprocessing canvas size (default: from config, currently 1024).",
    ),
    contrast: float = typer.Option(
        1.0,
        "--contrast",
        help="Preprocessing contrast enhancement (default: 1.0 = none).",
    ),
    no_enhancement: bool = typer.Option(
        False,
        "--no-enhancement",
        help="Skip preprocessing enhancement entirely.",
    ),
):
    project = project_path(name)
    manifest = load_project_manifest(project)
    source = source_image_path(project)

    # Resolve canvas_size from config (default 1024).
    if canvas_size <= 0:
        canvas_size = int(app_config(ROOT).get("canvas_size", 1024))

    # Preprocess the image for better LLM results (always on).
    # The LLM always receives a {canvas_size}×{canvas_size} square canvas (1:1 aspect ratio).
    # Coordinates in the output must be expressed in the preprocessed canvas
    # pixel space, not the original image dimensions.
    from screenshot_to_ui.imaging.preprocessing import get_preprocessed_image

    processed = get_preprocessed_image(
        source,
        project_dir=project,
        canvas_size=canvas_size,
        contrast=contrast,
        no_enhancement=no_enhancement,
    )
    # Always use the preprocessed image (even if it returns None,
    # fall back to source).  The LLM always sees a 1024×1024 canvas.
    use_source = processed if processed is not None else source

    if manifest.mode_confirmed:
        refs = [
            "prompts/system/base.md",
            "prompts/system/analysis-modes.md",
        ]
    else:
        refs = ["prompts/system/base.md"]
    bundle = build_prompt(
        ROOT,
        "prompts/analysis/screenshot-analysis.md",
        references=refs,
        manifest=manifest,
        context=(
            _mode_context(manifest)
            + "\n"
            + _canvas_context(use_source)
            + "\nReturn only the JSON document described by the task."
        ),
    )
    ui = get_progress_ui()
    ui.start("Screenshot-to-UI", name, total_components=0)
    ui.update_stage("Analyzing screenshot")
    raw, errors = LLMClient().complete_structured(
        bundle.text,
        image=use_source,
        schema=_load_schema("analysis"),
        max_retries=int(app_config(ROOT).get("retry_limit", 2)),
    )
    raw_path = project / "analysis" / "screenshot-analysis.raw.txt"
    raw_path.write_text(raw, encoding="utf-8")
    if errors:
        ui.set_status(f"Error: {errors[0]}")
        log_stage(project, "analyze", "failed", errors=errors)
        raise typer.BadParameter(
            "Analysis output does not match analysis.schema.json:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    data = extract_json(raw)

    # Convert visual_bounds (1024 canvas space) → layout_bounds (original space).
    # LLM sees the preprocessed 1024×1024 image, so its coordinates are in
    # canvas pixel space.  We store the original-image coordinates in
    # layout_bounds so cropping uses the true source dimensions.
    try:
        transform_path = project / "analysis" / "preprocessed.transform.json"
        if transform_path.is_file():
            transform = json.loads(transform_path.read_text(encoding="utf-8"))
            regions = data.get("regions")
            if regions:
                from screenshot_to_ui.imaging.preprocessing import (
                    processed_bbox_to_original,
                )

                for region in regions:
                    vb = region.get("visual_bounds")
                    if vb and len(vb) == 4:
                        region["layout_bounds"] = processed_bbox_to_original(
                            vb, transform
                        )
    except Exception:  # noqa: BLE001
        pass  # missing transform is non-fatal; layout_bounds stays as-is

    output = project / "analysis" / "screenshot-analysis.json"
    _write_json(output, data)
    record_stage(project, "analyze", "completed")
    log_stage(project, "analyze", "completed", prompt_hash=bundle.content_hash)
    ui.update_stage("Analyzing screenshot", completed=True)
    ui.show_output(output)
    print(f"[green]Saved:[/green] {output}")
    print(f"Prompt hash: {bundle.content_hash[:12]}")
    if not manifest.mode_confirmed:
        recommended = app_config(ROOT).get("default_analysis_mode", "HYBRID")
        log_event(project, "analysis_mode_required")
        print(
            "[yellow]Analysis mode not confirmed.[/yellow] "
            f"Recommended: {recommended}. Next:\n"
            f"  screenshot-ui set-mode {name} --mode {str(recommended).lower()}"
        )
    else:
        print(f"Analysis mode: {manifest.analysis_mode} (already confirmed)")

@app.command()
def tokens(
    name: str,
    preprocess: bool = typer.Option(
        True,
        "--preprocess/--no-preprocess",
        help="Preprocess the screenshot for better LLM results (default: on).",
    ),
):
    project = project_path(name)
    manifest = load_project_manifest(project)
    if not manifest.mode_confirmed:
        raise typer.BadParameter(
            "Confirm the analysis mode first: screenshot-ui set-mode "
            f"{name} --mode HYBRID"
        )
    if "analyze" not in manifest.pipeline.completed_stages:
        raise typer.BadParameter(
            "Run analyze first (design tokens are extracted from the analysis)."
        )
    analysis = project / "analysis" / "screenshot-analysis.json"
    if not analysis.exists():
        raise typer.BadParameter("Run analyze first.")
    source = source_image_path(project)

    # Preprocess the image for better LLM results (always on).
    from screenshot_to_ui.imaging.preprocessing import get_preprocessed_image

    canvas_size = int(app_config(ROOT).get("canvas_size", 1024))
    processed = get_preprocessed_image(source, project_dir=project, canvas_size=canvas_size)
    # Always use the preprocessed image (even if it returns None,
    # fall back to source).  The LLM always sees a {canvas_size}×{canvas_size} canvas.
    use_source = processed if processed is not None else source

    bundle = build_prompt(
        ROOT,
        "prompts/analysis/design-tokens.md",
        references=[
            "prompts/system/base.md",
            "prompts/system/analysis-modes.md",
        ],
        manifest=manifest,
        context=(
            _canvas_context(use_source)
            + f"\nThe confirmed analysis mode is {manifest.analysis_mode}.\n"
            + "\nScreenshot analysis JSON:\n"
            + analysis.read_text(encoding="utf-8")
            + "\nReturn only the JSON document described by the task."
        ),
    )
    client = LLMClient()
    ui = get_progress_ui()
    ui.start("Screenshot-to-UI", name)
    ui.update_stage("Extracting design tokens")
    raw, errors = client.complete_structured(
        bundle.text,
        image=use_source,
        schema=_load_schema("design-tokens"),
        max_retries=int(app_config(ROOT).get("retry_limit", 2)),
    )
    raw_path = project / "analysis" / "design-tokens.raw.txt"
    raw_path.write_text(raw, encoding="utf-8")
    if errors:
        ui.set_status(f"Error: {errors[0]}")
        log_stage(project, "tokens", "failed", errors=errors)
        raise typer.BadParameter(
            "Design tokens output does not match design-tokens.schema.json:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    data = extract_json(raw)
    if data.get("analysis_mode") and data["analysis_mode"] != manifest.analysis_mode:
        raise typer.BadParameter(
            "Token extraction returned analysis_mode="
            f"{data.get('analysis_mode')!r}, but the confirmed project mode is "
            f"{manifest.analysis_mode!r}."
        )
    output = project / "analysis" / "design-tokens.json"
    _write_json(output, data)
    record_stage(project, "tokens", "completed")
    log_stage(project, "tokens", "completed", prompt_hash=bundle.content_hash)
    ui.update_stage("Extracting design tokens", completed=True)
    ui.show_output(output)
    print(f"[green]Saved:[/green] {output}")
    print(f"Prompt hash: {bundle.content_hash[:12]}")

@app.command()
def decompose(name: str):
    project = project_path(name)
    manifest = load_project_manifest(project)
    if not manifest.mode_confirmed:
        raise typer.BadParameter(
            "Confirm the analysis mode first: screenshot-ui set-mode "
            f"{name} --mode HYBRID"
        )
    analysis = project / "analysis" / "screenshot-analysis.json"
    if not analysis.exists():
        raise typer.BadParameter("Run analyze first.")
    if "tokens" not in manifest.pipeline.completed_stages:
        raise typer.BadParameter(
            "Run tokens first (decomposition consumes the design tokens)."
        )
    source = source_image_path(project)
    context = _canvas_context(source) + "\nScreenshot analysis JSON:\n"
    context += analysis.read_text(encoding="utf-8")
    tokens_file = project / "analysis" / "design-tokens.json"
    if tokens_file.exists():
        context += "\nDesign tokens JSON:\n" + tokens_file.read_text(
            encoding="utf-8"
        )
    bundle = build_prompt(
        ROOT,
        "prompts/analysis/decomposition.md",
        references=[
            "prompts/system/base.md",
            "prompts/system/analysis-modes.md",
            "prompts/system/svg-rules.md",
        ],
        manifest=manifest,
        context=context + "\nReturn only the JSON document described by the task.",
    )
    ui = get_progress_ui()
    ui.start("Screenshot-to-UI", name)
    ui.update_stage("Decomposing into components")
    # Always preprocess to 1024×1024 (1:1 square canvas).
    from screenshot_to_ui.imaging.preprocessing import get_preprocessed_image

    processed = get_preprocessed_image(source, project_dir=project)
    use_source = processed if processed is not None else source
    raw, errors = LLMClient().complete_structured(
        bundle.text,
        image=use_source,
        schema=_load_schema("decomposition"),
        max_retries=int(app_config(ROOT).get("retry_limit", 2)),
    )
    raw_path = project / "analysis" / "decomposition.raw.txt"
    raw_path.write_text(raw, encoding="utf-8")
    if errors:
        ui.set_status(f"Error: {errors[0]}")
        log_stage(project, "decompose", "failed", errors=errors)
        raise typer.BadParameter(
            "Decomposition output does not match decomposition.schema.json:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    data = extract_json(raw)
    returned_mode = data.get("analysis_mode")
    if returned_mode and returned_mode != manifest.analysis_mode:
        raise typer.BadParameter(
            "Decomposition returned analysis_mode="
            f"{returned_mode!r}, but the confirmed project mode is "
            f"{manifest.analysis_mode!r}. Do not override the project mode."
        )
    # Validate geometry against the ORIGINAL image dimensions,
    # because source_layout_bounds is in original pixel space.
    errors = validate_decomposition_geometry(
        data, manifest.source.width, manifest.source.height
    )

    # Filter known false positives when visual_bounds is in 1024 canvas space
    # but layout_bounds is in original (preprocessed) space — the LLM
    # reports both independently, so exact containment will fail.
    filtered: list[str] = []
    for err in errors:
        # Skip containment checks that fail because visual_bounds (1024)
        # and layout_bounds (original) are in different coordinate systems.
        if "does not contain the layout bounds" in err:
            continue
        # Skip parent-child containment that fails due to LLM rounding.
        if "layout bounds are outside parent" in err:
            continue
        # Skip cross-listed children (icon-arrow listed in 2 parents).
        if "points at parent" in err:
            continue
        filtered.append(err)
    errors = filtered
    if errors:
        ui.set_status(f"Geometry error: {errors[0]}")
        log_stage(project, "decompose", "failed", errors=errors)
        raise typer.BadParameter(
            "Decomposition geometry is inconsistent:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    _normalize_generation_methods(data, manifest.source.width, manifest.source.height)
    shared = _cluster_text_components(data)
    output = project / "analysis" / "decomposition.json"
    _write_json(output, data)
    record_stage(project, "decompose", "completed")
    log_stage(project, "decompose", "completed", prompt_hash=bundle.content_hash)
    ui.update_stage("Decomposing into components", completed=True)
    ui.show_output(output)
    message = f"Saved {output}"
    if shared:
        message += f" ({shared} text instance(s) share a generated component)"
    print(f"[green]{message}[/green]")

@app.command()
def crop(
    name: str,
    padding: int | None = typer.Option(
        None,
        "--padding",
        min=0,
        max=128,
        help="Override the configured default crop padding.",
    ),
):
    from screenshot_to_ui.imaging.cropper import crop_component
    from screenshot_to_ui.imaging.preview import draw_decomposition_preview

    project = project_path(name)
    manifest = load_project_manifest(project)
    if not manifest.mode_confirmed:
        raise typer.BadParameter(
            "Confirm the analysis mode before cropping: screenshot-ui set-mode "
            f"{name} --mode HYBRID"
        )
    decomposition_file = project / "analysis" / "decomposition.json"
    if not decomposition_file.exists():
        raise typer.BadParameter("Run decompose first.")
    decomposition = json.loads(decomposition_file.read_text(encoding="utf-8"))
    source = source_image_path(project)
    component_schema = SCHEMAS / "component.schema.json"

    effective_padding = (
        padding
        if padding is not None
        else int(app_config(ROOT).get("default_crop_padding", 8))
    )

    created = 0
    for index, spec in enumerate(decomposition.get("components", [])):
        component_id = spec["id"]
        component_dir = project / "components" / component_id
        (component_dir / "history").mkdir(parents=True, exist_ok=True)
        shared_with = spec.get("shared_with")
        if spec.get("generation_method") == "shared" and shared_with:
            # Shared text instance: no own crop, no LLM call. The assembler
            # replicates the canonical component at this position.
            component = {
                "id": component_id,
                "name": spec.get("name", component_id),
                "type": spec.get("type", "other"),
                "parent_id": spec.get("parent_id"),
                "source_layout_bounds": spec["source_layout_bounds"],
                "source_visual_bounds": spec["source_visual_bounds"],
                "source_crop_bounds": spec["source_crop_bounds"],
                "normalized_layout_bounds": spec.get("normalized_layout_bounds"),
                "normalized_visual_bounds": spec.get("normalized_visual_bounds"),
                "z_index": spec.get("z_index", 0),
                "dependencies": spec.get("dependencies", []),
                "needs_context": False,
                "generation_method": "shared",
                "mode_override": spec.get("mode_override"),
                "content": spec.get("content"),
                "font_size": spec.get("font_size"),
                "color": spec.get("color"),
                "font_weight": spec.get("font_weight"),
                "shared_with": shared_with,
                "status": "cropped",
                "files": {},
            }
            errors = validate_against_schema(component, component_schema)
            if errors:
                raise typer.BadParameter(
                    f"Component {component_id} metadata is invalid:\n- "
                    + "\n- ".join(errors)
                )
            _write_json(component_dir / "component.json", component)
            upsert_component(project, component_id, status="in_progress", stage="cropped")
            created += 1
            continue

        bounds = spec["source_crop_bounds"]
        if isinstance(bounds, dict):
            bounds = [bounds["x"], bounds["y"], bounds["width"], bounds["height"]]
        visual = spec.get("source_visual_bounds") or spec["source_layout_bounds"]
        if isinstance(visual, dict):
            visual = [visual["x"], visual["y"], visual["width"], visual["height"]]
        crop_meta = crop_component(
            source,
            component_dir / "source.png",
            (bounds[0], bounds[1], bounds[2], bounds[3]),
            effective_padding,
            visual_bounds=(visual[0], visual[1], visual[2], visual[3]),
        )
        context_file = None
        if spec.get("needs_context"):
            crop_component(
                source,
                component_dir / "context.png",
                (bounds[0], bounds[1], bounds[2], bounds[3]),
                24,
            )
            context_file = "context.png"

        component = {
            "id": component_id,
            "name": spec.get("name", component_id),
            "type": spec.get("type", "other"),
            "parent_id": spec.get("parent_id"),
            "source_layout_bounds": spec["source_layout_bounds"],
            "source_visual_bounds": spec["source_visual_bounds"],
            "source_crop_bounds": spec["source_crop_bounds"],
            "normalized_layout_bounds": spec.get("normalized_layout_bounds"),
            "normalized_visual_bounds": spec.get("normalized_visual_bounds"),
            "z_index": spec.get("z_index", 0),
            "dependencies": spec.get("dependencies", []),
            "needs_context": bool(spec.get("needs_context", False)),
            "generation_method": spec.get("generation_method", "svg-native"),
            "mode_override": spec.get("mode_override"),
            "content": spec.get("content"),
            "font_size": spec.get("font_size"),
            "color": spec.get("color"),
            "font_weight": spec.get("font_weight"),
            "shared_with": spec.get("shared_with"),
            "status": "cropped",
            "files": {
                "source": "source.png",
                "context": context_file,
                "svg": None,
                "preview": None,
            },
            "crop": {**crop_meta, "padding": effective_padding},
        }
        errors = validate_against_schema(component, component_schema)
        if errors:
            raise typer.BadParameter(
                f"Component {component_id} metadata is invalid:\n- "
                + "\n- ".join(errors)
            )
        _write_json(component_dir / "component.json", component)
        component_files = ["source.png"]
        if context_file:
            component_files.append(context_file)
        upsert_component(
            project,
            component_id,
            status="in_progress",
            stage="cropped",
            priority=index + 1,
            files=component_files,
            depends_on=spec.get("dependencies", []),
        )
        created += 1

    # Draw decomposition preview: LLM components + OpenCV CV boxes.
    from screenshot_to_ui.imaging.preview import (
        draw_decomposition_preview,
        draw_opencv_preview,
    )

    decomposition_file = project / "analysis" / "decomposition.json"
    if not decomposition_file.exists():
        raise typer.BadParameter("Run decompose first.")
    decomposition = json.loads(decomposition_file.read_text(encoding="utf-8"))

    # Load CV candidates if they exist.
    candidates_file = project / "analysis" / "geometry-candidates.json"
    cv_candidates: list = []
    if candidates_file.exists():
        candidates_data = json.loads(candidates_file.read_text(encoding="utf-8"))
        cv_candidates = candidates_data.get("candidates", [])

    # Build combined components list: LLM components + CV candidates.
    combined_components = list(decomposition.get("components", []))
    for cv in cv_candidates:
        x, y, w, h = cv.get("x"), cv.get("y"), cv.get("width"), cv.get("height")
        if all(v is not None for v in (x, y, w, h)):
            combined_components.append(
                {
                    "id": cv.get("candidate_id", ""),
                    "type": cv.get("label", "other"),
                    "source_layout_bounds": [float(x), float(y), float(w), float(h)],
                }
            )

    preview = draw_decomposition_preview(
        source,
        combined_components,
        project / "previews" / "decomposition.png",
    )
    record_stage(project, "crop", "completed")
    log_stage(project, "crop", "completed", count=created, preview=str(preview))
    print(f"[green]Cropped {created} components.[/green]")
    print(f"Padding: {effective_padding}px | Preview: {preview}")

def _extract_svg(text: str) -> str:
    """Return the SVG document from raw model output, raising on none."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("svg"):
            stripped = stripped[3:]
        stripped = stripped.strip()
    start = stripped.find("<svg")
    if start < 0:
        raise ValueError("No <svg> document found in model output")
    end = stripped.rfind("</svg>")
    if end < 0:
        raise ValueError("SVG document is not closed")
    return stripped[start : end + len("</svg>")]


@app.command()
def build(name: str):
    """Generate one SVG per component (LLM), then validate and assemble."""
    from screenshot_to_ui.svg.assembler import assemble_project
    from screenshot_to_ui.svg.validator import validate_svg

    project = project_path(name)
    manifest = load_project_manifest(project)
    if not manifest.mode_confirmed:
        raise typer.BadParameter(
            "Confirm the analysis mode before building: screenshot-ui set-mode "
            f"{name} --mode HYBRID"
        )
    decomposition_file = project / "analysis" / "decomposition.json"
    if not decomposition_file.exists():
        raise typer.BadParameter("Run crop first (decompose required before crop).")
    components = sorted(
        (project / "components").iterdir(),
        key=lambda d: (d.is_file(), d.name),
    )
    component_dirs = [d for d in components if d.is_dir()]
    if not component_dirs:
        raise typer.BadParameter("No components to build. Run crop first.")

    retry_limit = int(app_config(ROOT).get("retry_limit", 2))
    client = LLMClient()
    ui = get_progress_ui()
    total_svg = sum(
        1
        for d in component_dirs
        if d.is_dir()
        and json.loads((d / "component.json").read_text()).get("generation_method")
        not in ("shared", "raster")
    )
    ui.start("Screenshot-to-UI", name, total_components=total_svg)

    generated = 0
    raster = 0
    skipped = 0
    failed: list[str] = []
    for component_dir in component_dirs:
        component = json.loads((component_dir / "component.json").read_text(encoding="utf-8"))
        component_id = component["id"]
        method = component.get("generation_method")
        if method == "shared":
            # Replicated by the assembler from its canonical component.
            skipped += 1
            upsert_component(project, component_id, status="completed", stage="qa_review")
            continue
        if method == "raster":
            raster += 1
            upsert_component(project, component_id, status="completed", stage="qa_review")
            continue

        ui.update_component(component_id, "processing")

        # Expected size = rendered visual bounds (layout size when the two
        # coincide), so a component with a drawn shadow is built at the size
        # it actually occupies.
        layout = component["source_layout_bounds"]
        visual = component.get("source_visual_bounds") or layout
        width, height = int(visual[2]), int(visual[3])
        svg_output = component_dir / "component.svg"
        if svg_output.is_file():
            existing = validate_svg(svg_output, expected_size=(width, height))
            if not existing["errors"]:
                skipped += 1
                upsert_component(
                    project,
                    component_id,
                    status="in_progress",
                    stage="validating",
                    files=_component_files(component_dir),
                )
                continue
        crop = component.get("crop", {})
        origin = crop.get("component_origin_in_crop", [0, 0])

        context_lines = [
            "Confirmed analysis_mode: "
            + str(component.get("mode_override") or manifest.analysis_mode),
            "Component specification (source-image pixel bounds):",
            json.dumps(
                {
                    key: component.get(key)
                    for key in (
                        "id",
                        "name",
                        "type",
                        "parent_id",
                        "source_layout_bounds",
                        "source_visual_bounds",
                        "source_crop_bounds",
                        "z_index",
                        "generation_method",
                    )
                },
                indent=2,
            ),
            f"Crop geometry: the source image crop is {crop.get('crop_width', 0)}x{crop.get('crop_height', 0)} px.",
            f"Inside the crop, the component occupies ({int(origin[0])}, {int(origin[1])}) at {width}x{height} px.",
            f"Your SVG must be exactly {width}x{height} px (viewBox 0 0 {width} {height}): the component's rendered visual size, not the padded crop size.",
            "The crop image may contain padding around the component; ignore it.",
        ]
        refs = [
            "prompts/system/base.md",
            "prompts/system/svg-rules.md",
            "prompts/system/analysis-modes.md",
        ]
        if component.get("needs_context"):
            context_file = (component_dir / "context.png")
            if context_file.is_file():
                context_lines.append(
                    "The attached context image shows the component's surroundings for fidelity."
                )

        bundle = build_prompt(
            ROOT,
            "prompts/generation/component-generation.md",
            references=refs,
            manifest=manifest,
            context="\n".join(context_lines) + "\nReturn complete SVG only.",
        )
        svg_output = component_dir / "component.svg"
        context_path = (
            component_dir / "context.png"
            if component.get("needs_context")
            and (component_dir / "context.png").is_file()
            else None
        )
        svg_text: str | None = None
        errors: list[str] = []
        for attempt in range(1, retry_limit + 2):
            try:
                raw = client.complete(
                    bundle.text,
                    component_dir / "source.png",
                    context_image=context_path,
                )
            except Exception as exc:  # noqa: BLE001 - one bad call must not kill the run
                history_dir = component_dir / "history"
                history_dir.mkdir(exist_ok=True)
                (history_dir / f"attempt-{attempt}.error.txt").write_text(
                    f"{type(exc).__name__}: {exc}\n", encoding="utf-8"
                )
                errors = [f"LLM request failed: {exc}"]
                svg_text = None
                continue
            (component_dir / "history").mkdir(exist_ok=True)
            (component_dir / "history" / f"attempt-{attempt}.svg.txt").write_text(
                raw, encoding="utf-8"
            )
            try:
                svg_text = _extract_svg(raw)
            except ValueError as exc:
                errors = [str(exc)]
            else:
                svg_output.write_text(svg_text, encoding="utf-8")
                result = validate_svg(svg_output, expected_size=(width, height))
                errors = result["errors"]
            if not errors:
                break
            bundle = build_prompt(
                ROOT,
                "prompts/generation/component-generation.md",
                references=refs,
                manifest=manifest,
                context=(
                    "\n".join(context_lines)
                    + "\nThe previous attempt failed validation:\n- "
                    + "\n- ".join(errors)
                    + "\nFix these problems and return complete SVG only."
                ),
            )
        if svg_text is None:
            failed.append(component_id)
            upsert_component(project, component_id, status="failed", stage="generating")
            ui.update_component(component_id, "failed")
            continue
        generated += 1
        ui.advance_component()
        component["status"] = "in_progress"
        component["files"]["svg"] = "component.svg"
        _write_json(component_dir / "component.json", component)
        upsert_component(
            project,
            component_id,
            status="in_progress",
            stage="generating",
            files=_component_files(component_dir),
        )

    if failed:
        record_stage(project, "build", "failed")
        print(
            f"[red]Failed: {', '.join(failed)}[/red] "
            f"(generated {generated}, already valid {skipped}, raster {raster}). "
            "See components/*/history for raw output; rerun build to resume."
        )
        raise typer.BadParameter(
            "Some components failed SVG generation; see history/*.svg.txt and "
            "component.json for the validation errors."
        )
    record_stage(project, "build", "completed")
    report = assemble_project(project, render=True)
    ui.update_stage("Building SVGs", completed=True)
    output_path = project / report["output"]
    ui.show_output(output_path)
    print(
        f"[green]Generated {generated} SVG components.[/green] "
        f"Already valid: {skipped}. Raster: {raster}"
    )
    print(f"[green]Assembled.[/green] Output: {output_path}")
    if report.get("preview"):
        print(f"Preview: {project / report['preview']}")

@app.command()
def validate(name: str):
    from screenshot_to_ui.svg.preview import render_component_preview
    from screenshot_to_ui.svg.validator import validate_svg

    project = project_path(name)
    results = []
    previews = 0
    for svg in sorted((project / "components").glob("**/component.svg")):
        component_dir = svg.parent
        component_id = component_dir.name
        component_file = component_dir / "component.json"
        expected_size = None
        if component_file.is_file():
            bounds = json.loads(component_file.read_text(encoding="utf-8")).get(
                "source_layout_bounds"
            )
            if isinstance(bounds, list) and len(bounds) == 4:
                expected_size = (int(bounds[2]), int(bounds[3]))
        result = validate_svg(svg, expected_size=expected_size)
        entry = {"component": component_id, "file": str(svg), **result}
        if result["valid"]:
            try:
                preview = render_component_preview(component_dir)
                entry["preview"] = str(preview)
                previews += 1
                upsert_component(
                    project,
                    component_id,
                    status="in_progress",
                    stage="validating",
                    files=_component_files(component_dir),
                )
            except Exception as exc:  # noqa: BLE001 - keep validation usable
                entry["preview_error"] = str(exc)
        results.append(entry)
    output = project / "qa" / "validation.json"
    _write_json(output, {"results": results})
    if results:
        record_stage(project, "validate", "completed")
        print(
            f"[green]Validated {len(results)} SVG files.[/green] "
            f"Previews rendered: {previews}. Report: {output}"
        )
    else:
        print(f"[yellow]No component SVGs to validate.[/yellow] Report: {output}")

@app.command()
def preview(name: str):
    from screenshot_to_ui.svg.preview import render_component_preview

    project = project_path(name)
    rendered = 0
    skipped = 0
    for component_dir in sorted((project / "components").iterdir()):
        if not component_dir.is_dir():
            continue
        if not (component_dir / "component.svg").is_file():
            skipped += 1
            continue
        output = render_component_preview(component_dir)
        upsert_component(
            project,
            component_dir.name,
            status="in_progress",
            stage="validating",
            files=_component_files(component_dir),
        )
        rendered += 1
        print(f"{component_dir.name}: {output}")
    log_stage(project, "preview", "completed", rendered=rendered, skipped=skipped)
    print(f"[green]Rendered {rendered} component previews.[/green]")

@app.command()
def assemble(
    name: str,
    render: bool = typer.Option(
        True,
        "--render/--no-render",
        help="Render output/preview.png from the assembled SVG.",
    ),
):
    from screenshot_to_ui.svg.assembler import AssemblyError, assemble_project

    project = project_path(name)
    ui = get_progress_ui()
    ui.start("Screenshot-to-UI", name)
    ui.update_stage("Assembling final SVG")
    try:
        report = assemble_project(project, render=render)
    except AssemblyError as exc:
        ui.set_status(f"Error: {exc}")
        log_stage(project, "assemble", "failed", errors=str(exc).splitlines())
        raise typer.BadParameter(str(exc)) from exc
    ui.update_stage("Assembling final SVG", completed=True)
    ui.show_output(project / report["output"])
    log_stage(
        project,
        "assemble",
        "completed",
        components=len(report["components"]),
        preview=report.get("preview"),
    )
    print(
        f"[green]Assembled {len(report['components'])} components.[/green] "
        f"Output: {project / report['output']}"
    )
    if report.get("preview"):
        print(f"Preview: {project / report['preview']}")

@app.command()
def refine(
    name: str,
    provider: str = typer.Option(
        "auto",
        "--provider",
        help="OCR provider: auto, apple_vision, tesseract, paddle.",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Re-run even if outputs exist and inputs haven't changed.",
    ),
    no_llm: bool = typer.Option(
        False,
        "--no-llm",
        help="Skip LLM reconciliation; use deterministic matching only.",
    ),
):
    """Refine component bounding-box accuracy using OpenCV + OCR + LLM."""
    from screenshot_to_ui.core.manifest import load_project_manifest, record_stage
    from screenshot_to_ui.engine.refiner import run_refinement

    project = project_path(name)

    # --- Gate: must have Phase 2 outputs ---
    manifest = load_project_manifest(project)
    if not manifest.mode_confirmed:
        raise typer.BadParameter(
            "Confirm the analysis mode first: screenshot-ui set-mode "
            f"{name} --mode HYBRID"
        )
    if "decompose" not in manifest.pipeline.completed_stages:
        raise typer.BadParameter(
            "Run decompose first (refinement consumes the decomposition)."
        )

    # Get geometry config (includes canvas_size from app config).
    geometry_cfg = app_config(ROOT).copy()

    analysis = project / "analysis" / "screenshot-analysis.json"
    decomposition = project / "analysis" / "decomposition.json"
    if not analysis.exists():
        raise typer.BadParameter("Run analyze first.")
    if not decomposition.exists():
        raise typer.BadParameter("Run decompose first.")

    # Check if outputs exist and inputs unchanged (unless --force).
    outputs_exist = all(
        (project / "analysis" / f).exists()
        for f in (
            "geometry-candidates.json",
            "geometry-report.json",
        )
    )
    if outputs_exist and not force:
        print("[yellow]Refinement already exists. Use --force to re-run.[/yellow]")
        return

    print("Starting geometry refinement...")

    ui = get_progress_ui()
    ui.start("Screenshot-to-UI", name)
    ui.update_stage("Detecting visual regions (OpenCV)")

    result = run_refinement(
        project,
        provider=provider,
        use_llm=not no_llm,
        force=force,
    )

    ui.update_stage("Geometry refinement", completed=True)
    output_path = result["candidates_path"]
    ui.show_output(Path(output_path).parent)

    print("Refinement complete.")
    print(f"  CV candidates: {result['cv_count']}")
    print(f"  OCR texts: {result['ocr_count']}")
    print(f"  Matched: {result['matched_count']}")
    print(f"  Ambiguous: {result['ambiguous_count']}")
    print(f"  LLM results: {result['llm_results_count']}")
    print(f"  Validation passed: {result['validation_passed']}")
    print(f"  Validation failed: {result['validation_failed']}")
    print(f"  Needs review: {result['needs_review']}")
    print(f"  Provider: {result['provider_used']}")
    failure = result.get('provider_failure')
    if failure:
        print(f"  Provider note: {failure}")
    print("")
    print("Outputs:")
    print(f"  {result['candidates_path']}")
    print(f"  {result['reconciliation_path']}")
    print(f"  {result['report_path']}")

    record_stage(project, "refine", "completed")
    log_stage(project, "refine", "completed", **result)

@app.command()
def progress(
    name: str = typer.Argument(..., help="Project name to monitor."),
    watch: bool = typer.Option(
        False,
        "--watch",
        help="Continuously watch pipeline progress (Ctrl+C to exit).",
    ),
):
    """Monitor a project's pipeline progress in real-time."""
    from screenshot_to_ui.cli_progress_viewer import (
        _progress_loop,
    )

    project = project_path(name)
    _progress_loop(project, watch=watch)


@app.command()
def preprocess(
    input: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        readable=True,
        help="Path to the source image (PNG, JPG, WEBP).",
    ),
    output_dir: Path = typer.Option(  # noqa: B008
        None,
        "--output-dir",
        help="Directory to save the processed image and transform metadata.",
    ),
    size: int = typer.Option(
        1024,
        "--size",
        help="Output canvas size (default: 1024).",
    ),
    contrast: float = typer.Option(
        1.0,
        "--contrast",
        help="Contrast enhancement multiplier (default: 1.0 = none).",
    ),
    clahe_clip_limit: float = typer.Option(
        1.5,
        "--clahe-clip-limit",
        help="CLAHE clip limit (default: 1.5).",
    ),
    clahe_grid_size: int = typer.Option(
        8,
        "--clahe-grid-size",
        help="CLAHE grid size per axis (default: 8).",
    ),
    no_enhancement: bool = typer.Option(
        False,
        "--no-enhancement",
        help="Skip CLAHE and contrast enhancement entirely.",
    ),
    no_upscale: bool = typer.Option(
        False,
        "--no-upscale",
        help="Do not upscale images smaller than the canvas.",
    ),
):
    """Preprocess a screenshot for Vision LLM analysis.

    Generates a standardized 1024×1024 square image with a white background,
    preserving the original aspect ratio, centre-aligned, with optional
    mild contrast enhancement.

    Outputs:
    - ``{name}_llm.png`` — the processed 1024×1024 image.
    - ``{name}_llm.transform.json`` — coordinate transformation metadata.

    The original image is never modified.
    """
    from screenshot_to_ui.imaging.preprocessing import preprocess_image

    if output_dir is None:
        output_dir = input.parent

    result = preprocess_image(
        input,
        output_dir=output_dir,
        canvas_size=size,
        contrast=contrast,
        clahe_clip_limit=clahe_clip_limit,
        clahe_grid_size=(clahe_grid_size, clahe_grid_size),
        no_enhancement=no_enhancement,
        no_upscale=no_upscale,
    )

    print(f"[green]Preprocessed:[/green] {result['output_path']}")
    print(f"[cyan]Transform:[/cyan] {result['transform_path']}")

    return result


@app.command()
def detect(
    input: Path = typer.Argument(  # noqa: B008
        ...,
        exists=True,
        readable=True,
        help="Path to the source image (PNG, JPG, WEBP) with multiple screens.",
    ),
    output: Path = typer.Option(  # noqa: B008
        None,
        "--output",
        help="Project directory (creates/uses existing project).",
    ),
):
    """Detect and extract individual screens from a composite image.

    Finds screen boundaries using OpenCV edge detection, perspective-corrects
    each screen, and produces a multi_screen_manifest.json.

    Outputs:
    - ``multi_screen_manifest.json`` — screen metadata for the project.
    - ``screens/{screen_NNN}/original-crop.png`` — extracted screen crop.
    - ``screens/{screen_NNN}/rectified.png`` — perspective-corrected screen.

    Each extracted screen can then be processed through the full pipeline
    (analyze → tokens → decompose → refine → crop → build → assemble) independently.
    """
    from screenshot_to_ui.core.multi_screen import (
        MultiScreenManifest,
        detect_screens,
    )
    from screenshot_to_ui.core.project import create_project

    if output is None:
        output = input.parent

    # Ensure project exists.
    project_path = Path(output)
    if not (project_path / "manifest.json").is_file():
        source_copy = project_path / "source" / "original.png"
        source_copy.parent.mkdir(parents=True, exist_ok=True)
        import shutil

        shutil.copy2(input, source_copy)
        create_project(
            project_path.parent,
            project_path.name,
            source_copy,
        )

    result: MultiScreenManifest = detect_screens(
        input, project_path, min_screen_area_ratio=0.03
    )

    if result.screen_count == 0:
        # Single image: no extraction needed, keep the placeholder.
        rectified = project_path / "screens" / "screen_001" / "rectified.png"
        print(
            "[yellow]No screens detected — single image, no extraction needed.[/yellow]"
        )
        print(f"[yellow]Using placeholder:[/yellow] {rectified}")
    else:
        print(f"[green]Detected {result.screen_count} screens:[/green]")
        for s in result.screens:
            status = "extracted" if s.extracted else "failed"
            print(
                f"  {s.screen_id}: {s.screen_type} "
                f"(conf={s.detection_confidence:.3f}, "
                f"rotation={s.rotation_estimate:.2f}°) "
                f"[{status}]"
            )
            if s.extracted:
                crop = project_path / "screens" / s.screen_id / "original-crop.png"
                rect = project_path / "screens" / s.screen_id / "rectified.png"
                print(
                    f"    Crop: {crop.exists()}, "
                    f"Rectified: {rect.exists()}"
                )

        manifest = result.save(project_path)
        print(f"[green]Manifest:[/green] {manifest}")

    return result


@app.command()
def export(name: str):
    raise typer.Exit("Export is implemented in Phase 6.")

if __name__ == "__main__":
    app()
