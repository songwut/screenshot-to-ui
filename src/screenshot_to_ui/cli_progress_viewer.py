"""Pipeline progress viewer for Screenshot-to-UI.

Two modes:
  1. Single snapshot — print the current pipeline status once.
  2. Watch mode  — continuously refresh the status in a single terminal
     panel (Ctrl+C to exit).

Usage:
    uv run screenshot-ui progress dashboard1
    uv run screenshot-ui progress dashboard1 --watch
"""

from __future__ import annotations

import time
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from screenshot_to_ui.config.loader import app_config, find_repo_root
from screenshot_to_ui.core.manifest import load_project_manifest

ROOT = find_repo_root()
PROJECTS = Path(app_config(ROOT).get("projects_dir", "projects"))


def _get_stage_status(manifest) -> dict[str, str]:
    """Get the status of all pipeline stages from the manifest."""
    stages = {
        "analyze": "not_started",
        "tokens": "not_started",
        "decompose": "not_started",
        "crop": "not_started",
        "refine": "not_started",
        "build": "not_started",
        "assemble": "not_started",
        "validate": "not_started",
        "preview": "not_started",
        "export": "not_started",
    }
    completed = manifest.pipeline.completed_stages
    for stage in stages:
        if stage in completed:
            stages[stage] = "completed"
    return stages


def _format_icon(status: str) -> Text:
    """Return a status icon."""
    return Text({
        "completed": "✓",
        "failed": "✗",
        "in_progress": "⟳",
        "pending": "○",
        "not_started": "○",
    }.get(status, "?"), style={"completed": "green", "failed": "red"}.get(status, "dim"))


def _render_panel(manifest) -> Panel:
    """Render the full pipeline progress panel."""
    stages = _get_stage_status(manifest)
    completed_count = sum(1 for s in stages.values() if s == "completed")
    total = len(stages)
    progress_pct = int(completed_count / total * 100) if total else 0

    # Header
    header = Text.assemble(
        Text("Pipeline Progress", style="bold blue"), "\n",
        Text(f"Stage {completed_count}/{total} ({progress_pct}%)\n", style="dim"),
    )

    # Stage list
    stage_lines = []
    for stage, status in stages.items():
        stage_lines.append(Text.assemble(
            _format_icon(status), " ", Text(f"{stage}: ", style="bold"),
            Text(status, style=f"bold {status}"),
        ))

    body = Text("\n").join(stage_lines)
    return Panel(Text.assemble(header, "\n", body),
                 title="Screenshot-to-UI Pipeline", border_style="blue")


def _render_text(manifest) -> str:
    """Render a single snapshot as plain text."""
    stages = _get_stage_status(manifest)
    completed_count = sum(1 for s in stages.values() if s == "completed")
    total = len(stages)
    progress_pct = int(completed_count / total * 100) if total else 0

    lines = [
        f"Project: {manifest.project_name}",
        f"Mode: {manifest.analysis_mode}",
        f"Source: {manifest.source.filename}",
        f"Progress: {completed_count}/{total} stages ({progress_pct}%)\n",
    ]
    for stage, status in stages.items():
        lines.append(f"  {_format_icon(status).plain} {stage}: {status}")
    return "\n".join(lines)


def _progress_loop(project_path: Path, watch: bool = False) -> None:
    """Run the progress viewer."""
    console = Console()

    if watch:
        console.print("[dim]Watching pipeline progress... (Ctrl+C to exit)[/dim]")
        last_hash = ""

        try:
            while True:
                try:
                    manifest = load_project_manifest(project_path)
                except FileNotFoundError:
                    manifest = None

                panel = _render_panel(manifest) if manifest else Panel(
                    "[yellow]Project not found or invalid manifest[/]",
                    title="Screenshot-to-UI Pipeline", border_style="yellow",
                )
                console.print(panel, end="")
                console.print()

                current_hash = str(manifest.model_dump())[-16:] if manifest else ""
                if current_hash != last_hash:
                    last_hash = current_hash
                    time.sleep(2)
                else:
                    time.sleep(0.5)
                console.clear()
        except KeyboardInterrupt:
            console.print("\n[dim]Stopped watching.[/dim]")
    else:
        try:
            manifest = load_project_manifest(project_path)
        except FileNotFoundError:
            console.print("[red]Project not found or invalid manifest[/red]")
            return
        console.print(_render_text(manifest))


app = typer.Typer()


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
    project_path = PROJECTS / name
    if not project_path.is_dir():
        raise typer.BadParameter(f"Project not found: {name}")
    _progress_loop(project_path, watch=watch)


if __name__ == "__main__":
    app()
