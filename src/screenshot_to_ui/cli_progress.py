"""Live pipeline progress display — text-only.

Shows a compact text panel with stage, component progress, and status.
Updates in-place as the GPU/LLM runs.

No Rich Progress widget (compatibility-safe).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.text import Text


def _status_icon(status: str) -> Text:
    return Text({
        "completed": "✓",
        "failed": "✗",
        "in_progress": "⟳",
        "pending": "○",
        "not_started": "○",
    }.get(status, "?"), style={"completed": "green", "failed": "red"}.get(status, "dim"))


def _render_panel(stage_name: str, components: list[dict[str, Any]], output_path: str | Path | None = None) -> Panel:
    """Render a progress panel without Rich Progress widget."""
    total = len(components) if components else 0
    completed = sum(1 for c in components if c.get("status") in ("completed",))
    in_progress = sum(1 for c in components if c.get("status") == "in_progress")

    header = Text.assemble(
        Text("Pipeline Progress", style="bold blue"), "\n",
        Text(f"Stage: {stage_name} | {completed}/{total} components ({in_progress} processing)\n", style="dim"),
    )

    # Current component being processed.
    current = next((c for c in components if c.get("status") == "in_progress"), None)
    if current:
        current_text = Text.assemble(
            Text("Current: ", style="bold yellow"),
            Text(f"{current.get('id', '?')} [{current.get('status', '?')}]\n", style="yellow"),
        )
    else:
        current_text = Text("\n")

    # Output path.
    if output_path:
        output_text = Text.assemble(Text("Output: ", style="bold green"), Text(str(output_path), style="green"))
    else:
        output_text = Text("\n")

    body = Text("\n").join([header, current_text, output_text])
    return Panel(body, title="Screenshot-to-UI Pipeline", border_style="blue")


# Singleton progress UI (created on first use).
_ui: ProgressUI | None = None


def get_progress_ui() -> ProgressUI:
    """Return the singleton ProgressUI, creating it on first call."""
    global _ui
    if _ui is None:
        _ui = ProgressUI()
    return _ui


class ProgressUI:
    """Minimal text-based progress panel for the pipeline.

    Shows:
    - Stage name + status
    - Component progress (X/Y processed)
    - Status messages (processing, done, error)
    - Output path when available
    """

    def __init__(self) -> None:
        self.console: Console | None = None
        self._stage_name: str = ""
        self._components: list[dict[str, Any]] = []
        self._output_path: str | Path | None = None
        self._started = False
        self._rendered = False

    def start(
        self,
        pipeline_name: str,
        project_name: str,
        total_components: int = 0,
    ) -> None:
        """Start the progress display."""
        if self._started:
            return
        self.console = Console()
        self._started = True
        self._stage_name = pipeline_name
        self._components = []
        self._rendered = False

    def update_stage(self, stage_name: str, completed: bool = False) -> None:
        """Update the current stage name and mark completed when done."""
        if not self._started:
            return
        self._stage_name = stage_name
        self._rendered = False
        self._show()

    def update_component(self, component_id: str, status: str = "processing") -> None:
        """Update per-component status."""
        if not self._started:
            return
        # Find or add the component.
        comp = next((c for c in self._components if c.get("id") == component_id), None)
        if comp:
            comp["status"] = status
        else:
            self._components.append({"id": component_id, "status": status})
        self._rendered = False
        self._show()

    def advance_component(self) -> None:
        """Advance the component progress."""
        if not self._started:
            return
        self._rendered = False
        self._show()

    def set_status(self, message: str) -> None:
        """Update the status line."""
        if not self._started:
            return
        self._rendered = False
        self._show()

    def show_output(self, output_path: str | Path) -> None:
        """Show the final output path."""
        if not self._started:
            return
        self._output_path = output_path
        self._rendered = False
        self._show()

    def _show(self) -> None:
        """Render the current state."""
        if not self._started or not self.console:
            return
        panel = _render_panel(
            self._stage_name,
            self._components,
            self._output_path,
        )
        self.console.print(panel, end="")
        self.console.print()
        self._rendered = True

    def stop(self) -> None:
        """Clean up."""
        self._started = False
