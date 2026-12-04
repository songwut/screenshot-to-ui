import pytest

from screenshot_to_ui.core.manifest import (
    Bounds,
    create_project_manifest,
    load_project_manifest,
    record_stage,
    save_project_manifest,
    set_analysis_mode,
    upsert_component,
)


def test_bounds_from_list():
    bounds = Bounds.from_list([1, 2, 30, 40])
    assert (bounds.x, bounds.y, bounds.width, bounds.height) == (1, 2, 30, 40)


def test_manifest_roundtrip(tmp_path):
    manifest = create_project_manifest(
        project_id="demo",
        source_filename="original.png",
        source_width=800,
        source_height=600,
    )
    save_project_manifest(tmp_path, manifest)

    loaded = load_project_manifest(tmp_path)
    assert loaded.project_id == "demo"
    assert loaded.source.width == 800
    assert loaded.design_system.grid_unit == 8
    assert loaded.created_at is not None
    assert loaded.updated_at is not None


def test_set_analysis_mode_persists_confirmation(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )

    updated = set_analysis_mode(tmp_path, "hybrid")
    assert updated.analysis_mode == "HYBRID"
    assert updated.mode_confirmed is True

    reloaded = load_project_manifest(tmp_path)
    assert reloaded.analysis_mode == "HYBRID"
    assert reloaded.mode_confirmed is True


def test_set_analysis_mode_rejects_unknown(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )
    with pytest.raises(ValueError):
        set_analysis_mode(tmp_path, "freeform")


def test_record_stage_and_components(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )

    record_stage(tmp_path, "analyze")
    upsert_component(
        tmp_path,
        "card-001",
        status="in_progress",
        stage="cropped",
        priority=1,
        files=["source.png"],
        depends_on=["icon-001"],
    )
    upsert_component(
        tmp_path,
        "card-001",
        status="completed",
        stage="completed",
        version=2,
    )

    manifest = load_project_manifest(tmp_path)
    assert manifest.pipeline.current_stage == "analyze"
    assert "analyze" in manifest.pipeline.completed_stages
    assert len(manifest.components) == 1
    component = manifest.components[0]
    assert component.status == "completed"
    assert component.stage == "completed"
    assert component.version == 2
    assert component.priority == 1
    assert component.files == ["source.png"]
    assert component.depends_on == ["icon-001"]
    assert manifest.progress.total == 1
    assert manifest.progress.completed == 1
    assert manifest.progress.failed == 0
    assert manifest.progress.pending == 0


def test_upsert_component_rejects_unknown_status(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )
    with pytest.raises(ValueError):
        upsert_component(tmp_path, "card-001", status="cropped")


def test_progress_counts_pending_and_failed(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )
    upsert_component(tmp_path, "a", status="completed", stage="completed")
    upsert_component(tmp_path, "b", status="failed", stage="failed")
    upsert_component(tmp_path, "c", status="pending")

    manifest = load_project_manifest(tmp_path)
    assert manifest.progress.total == 3
    assert manifest.progress.completed == 1
    assert manifest.progress.failed == 1
    assert manifest.progress.pending == 1
