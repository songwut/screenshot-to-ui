from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image

from screenshot_to_ui.config.loader import app_config, find_repo_root
from screenshot_to_ui.core.manifest import (
    ANALYSIS_MODES,
    create_project_manifest,
    save_project_manifest,
)
from screenshot_to_ui.core.tracker import log_event

# Canonical per-project layout (docs/project-structure.md).
# Unified structure: every project (single or multi-screen) has a screens/
# directory.  Single-screen projects have exactly one screen_001/ folder;
# multi-screen projects have screen_001/, screen_002/, etc.
PROJECT_DIRS = [
    "source",
    "analysis",
    "components",
    "assets",
    "qa/comparisons",
    "output/exports",
    "previews",
    "logs",
    "screens/screen_001",
]


def _validate_project_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Project name must not be empty")
    if cleaned != name or "/" in name or "\\" in name or name in {".", ".."}:
        raise ValueError(f"Invalid project name: {name!r}")
    return cleaned


def _resolve_mode(analysis_mode: str | None) -> tuple[str | None, str | None]:
    """Return (mode, source) where source is 'argument', 'config' or None."""
    if analysis_mode is not None:
        normalized = analysis_mode.strip().upper()
        if normalized not in ANALYSIS_MODES:
            raise ValueError(f"Unknown analysis mode: {analysis_mode}")
        return normalized, "argument"

    configured = app_config(find_repo_root()).get("analysis_mode")
    if configured:
        normalized = str(configured).strip().upper()
        if normalized not in ANALYSIS_MODES:
            raise ValueError(f"Unknown analysis_mode in config: {configured}")
        return normalized, "config"
    return None, None


def create_project(
    projects_dir: Path,
    name: str,
    image_path: Path,
    analysis_mode: str | None = None,
) -> Path:
    name = _validate_project_name(name)
    source = image_path.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)

    project = projects_dir / name
    if project.exists():
        raise FileExistsError(f"Project already exists: {project}")

    with Image.open(source) as image:
        width, height = image.size

    for directory in PROJECT_DIRS:
        (project / directory).mkdir(parents=True, exist_ok=True)

    filename = f"original{source.suffix.lower()}"
    target = project / "source" / filename
    target.write_bytes(source.read_bytes())

    # Unified screen structure: copy source as screen_001 for single-screen.
    # Multi-screen projects (via detect) will replace these with actual crops.
    screen_crop = project / "screens" / "screen_001" / "original-crop.png"
    screen_rect = project / "screens" / "screen_001" / "rectified.png"
    shutil.copy2(source, screen_crop)
    shutil.copy2(source, screen_rect)

    (project / "logs" / "pipeline.jsonl").touch()
    (project / "logs" / "events.jsonl").touch()

    preset_mode, mode_source = _resolve_mode(analysis_mode)
    config = app_config(find_repo_root())
    design_system = config.get("design_system") or {}

    manifest = create_project_manifest(
        project_id=name,
        project_name=name,
        source_filename=filename,
        source_width=width,
        source_height=height,
        grid_unit=int(design_system.get("grid_unit", 8)),
        spacing_scale=design_system.get("spacing_scale"),
    )
    if preset_mode:
        manifest.analysis_mode = preset_mode  # type: ignore[assignment]
        manifest.mode_confirmed = True

    save_project_manifest(project, manifest)
    log_event(
        project,
        "project_created",
        source_filename=filename,
        analysis_mode=preset_mode,
        mode_source=mode_source,
    )
    return project


def source_image_path(project_dir: Path) -> Path:
    """Return the source image path for pipeline commands.

    Prefers the rectified image from the unified screen structure
    (``screens/screen_001/rectified.png``) when it exists and differs
    from the original source.  Falls back to the manifest's source file
    for backward compatibility.
    """
    from screenshot_to_ui.core.manifest import load_project_manifest

    manifest = load_project_manifest(project_dir)
    rectified = project_dir / "screens" / "screen_001" / "rectified.png"
    if rectified.is_file():
        # If the rectified image differs from the source, use it.
        source = project_dir / "source" / manifest.source.filename
        if rectified.resolve() != source.resolve():
            return rectified
    return project_dir / "source" / manifest.source.filename
