from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from screenshot_to_ui.config.loader import find_repo_root
from screenshot_to_ui.core.models import Bounds as CoreBounds
from screenshot_to_ui.validators.json_validator import validate_against_schema

AnalysisMode = Literal["EXACT", "DESIGN", "HYBRID"]
ANALYSIS_MODES = ("EXACT", "DESIGN", "HYBRID")
MANIFEST_FILENAME = "manifest.json"

COMPONENT_STATUSES = (
    "pending",
    "in_progress",
    "completed",
    "failed",
    "needs_revision",
)
COMPONENT_STAGES = (
    "pending",
    "analyzing",
    "cropping",
    "cropped",
    "generating",
    "validating",
    "qa_review",
    "completed",
    "failed",
    "needs_revision",
)

ComponentStatus = Literal[
    "pending", "in_progress", "completed", "failed", "needs_revision"
]
ComponentStage = Literal[
    "pending",
    "analyzing",
    "cropping",
    "cropped",
    "generating",
    "validating",
    "qa_review",
    "completed",
    "failed",
    "needs_revision",
]

DEFAULT_SPACING_SCALE = [4, 8, 12, 16, 24, 32, 40, 48, 64]

# Bounds now lives in core/models.py (shared with the decomposition models).
Bounds = CoreBounds  # re-export for backward compatibility

# --- Project manifest --------------------------------------------------------

class SourceInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)

class DesignSystem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grid_unit: int = Field(default=8, gt=0)
    spacing_scale: list[int] = Field(
        default_factory=lambda: list(DEFAULT_SPACING_SCALE)
    )

class PipelineState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_stage: str = "created"
    completed_stages: list[str] = Field(default_factory=list)
    failed_stages: list[str] = Field(default_factory=list)

class ComponentRef(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    id: str
    version: int = Field(default=1, gt=0)
    status: ComponentStatus = "pending"
    stage: ComponentStage = "pending"
    priority: int = Field(default=0, ge=0)
    files: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)

class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total: int = Field(default=0, ge=0)
    completed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    pending: int = Field(default=0, ge=0)

def compute_progress(components: list[ComponentRef]) -> Progress:
    total = len(components)
    completed = sum(1 for c in components if c.status == "completed")
    failed = sum(1 for c in components if c.status == "failed")
    return Progress(
        total=total,
        completed=completed,
        failed=failed,
        pending=max(total - completed - failed, 0),
    )

class ProjectManifest(BaseModel):
    """Source of truth for a single project's configuration and state."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    project_id: str
    project_name: str = ""
    version: str = "1.0.0"
    status: str = "created"
    analysis_mode: AnalysisMode | None = None
    mode_confirmed: bool = False
    source: SourceInfo
    design_system: DesignSystem = Field(default_factory=DesignSystem)
    pipeline: PipelineState = Field(default_factory=PipelineState)
    components: list[ComponentRef] = Field(default_factory=list)
    progress: Progress = Field(default_factory=Progress)
    screen_count: int = 0
    screen_ids: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

def manifest_path(project_dir: Path) -> Path:
    return project_dir / MANIFEST_FILENAME

def manifest_schema_path() -> Path:
    return find_repo_root() / "schemas" / "manifest.schema.json"

def utc_now() -> datetime:
    return datetime.now(UTC)

def create_project_manifest(
    project_id: str,
    source_filename: str,
    source_width: int,
    source_height: int,
    project_name: str | None = None,
    grid_unit: int = 8,
    spacing_scale: list[int] | None = None,
) -> ProjectManifest:
    now = utc_now()
    return ProjectManifest(
        project_id=project_id,
        project_name=project_name or project_id,
        source=SourceInfo(
            filename=source_filename,
            width=source_width,
            height=source_height,
        ),
        design_system=DesignSystem(
            grid_unit=grid_unit,
            spacing_scale=list(spacing_scale or DEFAULT_SPACING_SCALE),
        ),
        created_at=now,
        updated_at=now,
    )

def load_project_manifest(project_dir: Path) -> ProjectManifest:
    path = manifest_path(project_dir)
    if not path.is_file():
        raise FileNotFoundError(path)
    return ProjectManifest.model_validate_json(path.read_text(encoding="utf-8"))

def validate_project_manifest(manifest: ProjectManifest) -> list[str]:
    return validate_against_schema(
        manifest.model_dump(mode="json"), manifest_schema_path()
    )

def save_project_manifest(
    project_dir: Path, manifest: ProjectManifest
) -> ProjectManifest:
    """Validate and write the manifest atomically."""
    manifest.updated_at = utc_now()
    manifest.progress = compute_progress(manifest.components)
    errors = validate_project_manifest(manifest)
    if errors:
        raise ValueError("Manifest failed schema validation: " + "; ".join(errors))
    path = manifest_path(project_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)
    return manifest

# Stages whose results are derived from the analysis mode.  When the confirmed
# mode changes, a stage is stale if it completed, failed or is currently
# running: its normalized output no longer matches the confirmed mode.
_MODE_DEPENDENT_STAGES = ("tokens", "decompose", "refine", "crop", "build", "assemble")

# Analysis artifacts whose contents depend on the mode.  The initial screenshot
# analysis is mode-independent raw geometry and is deliberately kept, so a mode
# change never discards the one stage that measured the original image.
_MODE_DEPENDENT_ARTIFACTS = (
    "analysis/design-tokens.json",
    "analysis/design-tokens.raw.txt",
    "analysis/decomposition.json",
    "analysis/decomposition.raw.txt",
    "analysis/geometry-candidates.json",
    "analysis/geometry-reconciliation.json",
    "analysis/geometry-reconciliation.raw.txt",
    "analysis/geometry-report.json",
    "previews/decomposition.png",
)


def invalidate_mode_dependent_stages(
    manifest: ProjectManifest,
) -> bool:
    """Reset every downstream stage whose results derive from the confirmed
    analysis mode.  Returns True when anything was reset."""
    stages = set(
        manifest.pipeline.completed_stages + manifest.pipeline.failed_stages
    )
    if manifest.pipeline.current_stage in _MODE_DEPENDENT_STAGES:
        stages.add(manifest.pipeline.current_stage)
    stale = stages & set(_MODE_DEPENDENT_STAGES)
    if not stale and not manifest.components:
        return False
    for stage in stale:
        if stage in manifest.pipeline.completed_stages:
            manifest.pipeline.completed_stages.remove(stage)
        if stage in manifest.pipeline.failed_stages:
            manifest.pipeline.failed_stages.remove(stage)
    manifest.components.clear()
    return True


def remove_mode_dependent_artifacts(project_dir: Path) -> list[Path]:
    """Delete the mode-derived files, and component dirs, that a mode change
    invalidates.  The screenshot analysis itself is kept."""
    removed: list[Path] = []
    for relative in _MODE_DEPENDENT_ARTIFACTS:
        path = project_dir / relative
        if path.is_file():
            path.unlink()
            removed.append(path)
    components = project_dir / "components"
    if components.is_dir():
        shutil.rmtree(components)
        removed.append(components)
    return removed


def set_analysis_mode(project_dir: Path, mode: str) -> ProjectManifest:
    normalized = mode.strip().upper()
    if normalized not in ("EXACT", "DESIGN", "HYBRID"):
        raise ValueError(f"Unknown analysis mode: {mode}")
    manifest = load_project_manifest(project_dir)
    previous_mode = manifest.analysis_mode if manifest.mode_confirmed else None
    manifest.analysis_mode = normalized  # type: ignore[assignment]
    manifest.mode_confirmed = True
    if manifest.status in {"created", "analysis_pending"}:
        manifest.status = "analysis_ready"
    if previous_mode is not None and previous_mode != normalized:
        changed = invalidate_mode_dependent_stages(manifest)
        if changed:
            manifest.status = "analysis_ready"
            remove_mode_dependent_artifacts(project_dir)
    return save_project_manifest(project_dir, manifest)

def record_stage(
    project_dir: Path,
    stage: str,
    status: Literal["started", "completed", "failed"] = "completed",
) -> ProjectManifest:
    manifest = load_project_manifest(project_dir)
    manifest.pipeline.current_stage = stage
    if status == "completed":
        manifest.status = f"{stage}_completed"
        if stage not in manifest.pipeline.completed_stages:
            manifest.pipeline.completed_stages.append(stage)
    elif status == "failed":
        if stage not in manifest.pipeline.failed_stages:
            manifest.pipeline.failed_stages.append(stage)
    else:
        manifest.status = f"{stage}_running"
    return save_project_manifest(project_dir, manifest)

def upsert_component(
    project_dir: Path,
    component_id: str,
    status: str = "pending",
    stage: str | None = None,
    version: int | None = None,
    priority: int | None = None,
    files: list[str] | None = None,
    depends_on: list[str] | None = None,
) -> ProjectManifest:
    if status not in COMPONENT_STATUSES:
        raise ValueError(
            f"Unknown component status: {status}. "
            f"Use one of {', '.join(COMPONENT_STATUSES)}"
        )
    if stage is not None and stage not in COMPONENT_STAGES:
        raise ValueError(
            f"Unknown component stage: {stage}. "
            f"Use one of {', '.join(COMPONENT_STAGES)}"
        )

    manifest = load_project_manifest(project_dir)
    for component in manifest.components:
        if component.id == component_id:
            component.status = status  # type: ignore[assignment]
            if stage is not None:
                component.stage = stage  # type: ignore[assignment]
            if version is not None:
                component.version = version
            if priority is not None:
                component.priority = priority
            if files is not None:
                component.files = list(files)
            if depends_on is not None:
                component.depends_on = list(depends_on)
            break
    else:
        manifest.components.append(
            ComponentRef(
                id=component_id,
                version=version or 1,
                status=status,  # type: ignore[arg-type]
                stage=stage or "pending",  # type: ignore[arg-type]
                priority=priority or 0,
                files=list(files or []),
                depends_on=list(depends_on or []),
            )
        )
    return save_project_manifest(project_dir, manifest)
