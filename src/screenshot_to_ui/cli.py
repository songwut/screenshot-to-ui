from __future__ import annotations

import json
from pathlib import Path

import typer
from rich import print

from screenshot_to_ui.config.loader import app_config, find_repo_root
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
def doctor():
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
def analyze(name: str):
    project = project_path(name)
    manifest = load_project_manifest(project)
    source = source_image_path(project)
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
            + "\nReturn only the JSON document described by the task."
        ),
    )
    result = LLMClient().complete(bundle.text, source)
    data = extract_json(result)
    raw_path = project / "analysis" / "screenshot-analysis.raw.txt"
    errors = validate_against_schema(data, SCHEMAS / "analysis.schema.json")
    if errors:
        raw_path.write_text(result, encoding="utf-8")
        log_stage(project, "analyze", "failed", errors=errors)
        raise typer.BadParameter(
            "Analysis output does not match analysis.schema.json:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    output = project / "analysis" / "screenshot-analysis.json"
    _write_json(output, data)
    record_stage(project, "analyze", "completed")
    log_stage(project, "analyze", "completed", prompt_hash=bundle.content_hash)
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
def tokens(name: str):
    raise typer.Exit("Token extraction is implemented in Phase 2.")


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
    source = source_image_path(project)
    bundle = build_prompt(
        ROOT,
        "prompts/analysis/decomposition.md",
        references=[
            "prompts/system/base.md",
            "prompts/system/analysis-modes.md",
            "prompts/system/svg-rules.md",
        ],
        manifest=manifest,
        context="Screenshot analysis JSON:\n" + analysis.read_text(encoding="utf-8"),
    )
    result = LLMClient().complete(bundle.text, source)
    data = extract_json(result)
    returned_mode = data.get("analysis_mode")
    if returned_mode and returned_mode != manifest.analysis_mode:
        raise typer.BadParameter(
            "Decomposition returned analysis_mode="
            f"{returned_mode!r}, but the confirmed project mode is "
            f"{manifest.analysis_mode!r}. Do not override the project mode."
        )
    errors = validate_against_schema(data, SCHEMAS / "decomposition.schema.json")
    if errors:
        raw_path = project / "analysis" / "decomposition.raw.txt"
        raw_path.write_text(result, encoding="utf-8")
        log_stage(project, "decompose", "failed", errors=errors)
        raise typer.BadParameter(
            "Decomposition output does not match decomposition.schema.json:\n- "
            + "\n- ".join(errors)
            + f"\nRaw output kept at {raw_path}"
        )
    output = project / "analysis" / "decomposition.json"
    _write_json(output, data)
    record_stage(project, "decompose", "completed")
    log_stage(project, "decompose", "completed", prompt_hash=bundle.content_hash)
    print(f"[green]Saved:[/green] {output}")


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
        bounds = spec["source_crop_bounds"]
        crop_meta = crop_component(
            source,
            component_dir / "source.png",
            (bounds[0], bounds[1], bounds[2], bounds[3]),
            effective_padding,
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

    preview = draw_decomposition_preview(
        source,
        decomposition.get("components", []),
        project / "previews" / "decomposition.png",
    )
    record_stage(project, "crop", "completed")
    log_stage(project, "crop", "completed", count=created, preview=str(preview))
    print(f"[green]Cropped {created} components.[/green]")
    print(f"Padding: {effective_padding}px | Preview: {preview}")


@app.command()
def build(name: str):
    raise typer.Exit("Component generation is implemented in Phase 3 (SVG generation).")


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
    try:
        report = assemble_project(project, render=render)
    except AssemblyError as exc:
        log_stage(project, "assemble", "failed", errors=str(exc).splitlines())
        raise typer.BadParameter(str(exc)) from exc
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
def qa(name: str):
    raise typer.Exit("Quality assurance is implemented in Phase 5.")


@app.command()
def export(name: str):
    raise typer.Exit("Export is implemented in Phase 6.")


if __name__ == "__main__":
    app()
