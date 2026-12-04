from pathlib import Path
import json
import typer
from rich import print
from PIL import Image
from screenshot_to_ui.core.project import create_project
from screenshot_to_ui.core.tracker import read_status, log_event
from screenshot_to_ui.engines.llm_client import LLMClient

app = typer.Typer(help="Screenshot-to-UI local reconstruction pipeline")
PROJECTS = Path("projects")


def project_path(name: str) -> Path:
    path = PROJECTS / name
    if not path.is_dir():
        raise typer.BadParameter(f"Project not found: {name}")
    return path


@app.command()
def doctor():
    print("[bold]Screenshot-to-UI doctor[/bold]")
    print(f"Python project: [green]OK[/green]")
    try:
        client = LLMClient()
        print(f"LLM endpoint: {client.base_url}")
        print(f"LLM model: {client.model}")
    except Exception as exc:
        print(f"[yellow]LLM not configured:[/yellow] {exc}")
    try:
        import resvg_py
        print("[green]resvg-py import: OK[/green]")
    except Exception as exc:
        print(f"[yellow]resvg-py unavailable:[/yellow] {exc}")


@app.command("new")
def new_project(
    name: str = typer.Argument(...),
    input: Path = typer.Option(..., "--input", exists=True, readable=True)
):
    path = create_project(PROJECTS, name, input)
    print(f"[green]Created:[/green] {path}")


@app.command()
def status(name: str):
    data = read_status(project_path(name))
    print(json.dumps(data, indent=2, ensure_ascii=False))


@app.command()
def analyze(name: str):
    project = project_path(name)
    data = json.loads((project / "project.json").read_text())
    source = project / data["source"]
    prompt = Path("prompts/analysis/screenshot-analysis.md").read_text()
    prompt = prompt + "\\n\\nReturn the required JSON for this image."
    result = LLMClient().complete(prompt, source)
    output = project / "analysis" / "screenshot-analysis.json"
    output.write_text(result, encoding="utf-8")
    log_event(project, "analysis_completed", output=str(output))
    print(f"[green]Saved:[/green] {output}")


@app.command()
def decompose(name: str):
    project = project_path(name)
    analysis = project / "analysis" / "screenshot-analysis.json"
    if not analysis.exists():
        raise typer.BadParameter("Run analyze first.")
    data = json.loads((project / "project.json").read_text())
    source = project / data["source"]
    prompt = Path("prompts/analysis/decomposition.md").read_text()
    prompt += "\\n\\nScreenshot analysis:\\n" + analysis.read_text()
    result = LLMClient().complete(prompt, source)
    output = project / "analysis" / "layout.json"
    output.write_text(result, encoding="utf-8")
    log_event(project, "decomposition_completed", output=str(output))
    print(f"[green]Saved:[/green] {output}")


@app.command()
def crop(name: str, padding: int = typer.Option(8, min=0, max=128)):
    from screenshot_to_ui.core.manifest import LayoutManifest
    from screenshot_to_ui.imaging.cropper import crop_component

    project = project_path(name)
    layout_file = project / "analysis" / "layout.json"
    if not layout_file.exists():
        raise typer.BadParameter("Run decompose first.")
    manifest = LayoutManifest.model_validate_json(layout_file.read_text())
    data = json.loads((project / "project.json").read_text())
    source = project / data["source"]
    results = []
    for component in manifest.components:
        b = component.crop_bounds
        output = project / "crops" / "components" / f"{component.id}.png"
        metadata = crop_component(
            source, output, (b.x, b.y, b.width, b.height), padding
        )
        results.append({"id": component.id, "file": str(output), **metadata})
    (project / "analysis" / "crop-manifest.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    log_event(project, "crops_created", count=len(results))
    print(f"[green]Cropped {len(results)} components.[/green]")


@app.command()
def build(name: str):
    raise typer.Exit("Build stage is scaffolded; implement component generation adapter next.")


@app.command()
def validate(name: str):
    from screenshot_to_ui.svg.validator import validate_svg
    project = project_path(name)
    results = []
    for svg in sorted((project / "components").glob("**/*.svg")):
        result = validate_svg(svg)
        results.append({"file": str(svg), **result})
    output = project / "reports" / "validation.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"[green]Validated {len(results)} SVG files.[/green] Report: {output}")


@app.command()
def assemble(name: str):
    raise typer.Exit("Assembly stage requires component manifest and ID-safe defs merging; not enabled in starter.")


@app.command()
def qa(name: str):
    raise typer.Exit("Visual QA stage is scaffolded; implement comparison and review adapter next.")


@app.command()
def export(name: str):
    raise typer.Exit("Export stage is scaffolded; implement export profiles next.")


if __name__ == "__main__":
    app()
