"""Live pipeline progress display using Rich.

Shows a compact panel with stage, component progress, and status —
updates in-place as the GPU/LLM runs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from rich.console import Group
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.text import Text

# Singleton progress UI (created on first use).
_ui: ProgressUI | None = None


def get_progress_ui() -> ProgressUI:
    """Return the singleton ProgressUI, creating it on first call."""
    global _ui
    if _ui is None:
        _ui = ProgressUI()
    return _ui


class ProgressUI:
    """Minimal Rich-based progress panel for the pipeline.

    Shows:
    - Stage name + spinner
    - Component progress (X/Y)
    - Status messages (processing, done, error)
    - Output path when available
    """

    def __init__(self) -> None:
        self.progress = Progress(
            SpinnerColumn(spinner_name="dots"),
            TextColumn("[bold blue]{task.name}[/]"),
            BarColumn(complete_style="blue", finished_style="green"),
            TextColumn("[dim]{task.percentage:.0f}%[/]"),
            TimeElapsedColumn(),
            console=None,  # Lazy init
            transient=False,
        )
        self._group: Group | None = None
        self._stage_task: int | None = None
        self._comp_task: int | None = None
        self._status_text: Text | None = None
        self._started = False

    def start(
        self,
        pipeline_name: str,
        project_name: str,
        total_components: int = 0,
    ) -> None:
        """Start the progress display."""
        if self._started:
            return
        # Lazy console init.
        from rich.console import Console
        self.console = Console()
        self._started = True

        now = datetime.now(UTC).strftime("%H:%M:%S UTC")

        # Status message.
        self._status_text = Text(f"[dim]{pipeline_name} · {project_name} · {now}[/dim]")

        # Stage task (single, replaces itself).
        self._stage_task = self.progress.add_task(
            "[bold]Stage[/]", total=1, visible=False
        )

        # Component progress (if any).
        self._comp_task = (
            self.progress.add_task(
                "[bold cyan]Components[/]",
                total=total_components if total_components > 0 else None,
            )
            if total_components > 0
            else None
        )

        self._group = Group(self._status_text, self.progress)
        self.progress.start()
        self._show()

    def update_stage(self, stage_name: str, completed: bool = False) -> None:
        """Update the current stage name and mark completed when done."""
        if not self._started:
            return
        task = self.progress.tasks[self._stage_task]  # type: ignore[index]
        task.name = f"[bold]Stage: {stage_name}[/]"
        if completed:
            task.visible = True
            self.progress.update(self._stage_task, completed=True)  # type: ignore[arg-type]
        self._show()

    def update_component(self, component_id: str, status: str = "processing") -> None:
        """Update per-component status."""
        if not self._started or self._comp_task is None:
            return
        task = self.progress.tasks[self._comp_task]  # type: ignore[index]
        task.name = f"[bold cyan]Components[/]  {component_id} [{status}]"
        task.total = self.progress.tasks[self._comp_task].total  # type: ignore[index
        self._show()

    def advance_component(self) -> None:
        """Advance the component progress bar."""
        if not self._started or self._comp_task is None:
            return
        self.progress.advance(self._comp_task)  # type: ignore[arg-type]
        self._show()

    def set_status(self, message: str) -> None:
        """Update the status line."""
        if not self._started:
            return
        self._status_text = Text(f"[dim]{message}[/dim]")
        self._show()

    def show_output(self, output_path: str | Path) -> None:
        """Show the final output path."""
        if not self._started:
            return
        self._status_text = Text(
            f"[green]Output:[/green] [bold]{output_path}[/]"
        )
        self._show()

    def show_error(self, error_msg: str) -> None:
        """Show an error message."""
        if not self._started:
            return
        self._status_text = Text(f"[red]Error:[/red] {error_msg}")
        self._show()

    def _show(self) -> None:
        """Render the current state."""
        if self._group is None:
            return
        self.console.print(self._group)

    def stop(self) -> None:
        """Clean up."""
        self._started = False
        if hasattr(self, "progress"):
            self.progress.stop()
