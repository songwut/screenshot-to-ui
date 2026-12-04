import pytest

from screenshot_to_ui.core.decomposition import Bounds
from screenshot_to_ui.core.manifest import (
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


def test_mode_change_invalidates_downstream(tmp_path):
    manifest = create_project_manifest("demo", "original.png", 800, 600)
    save_project_manifest(tmp_path, manifest)
    set_analysis_mode(tmp_path, "exact")

    record_stage(tmp_path, "analyze")
    record_stage(tmp_path, "tokens")
    record_stage(tmp_path, "decompose")
    upsert_component(tmp_path, "card-001", status="completed", stage="completed")
    tokens_file = tmp_path / "analysis" / "design-tokens.json"
    tokens_file.parent.mkdir(parents=True, exist_ok=True)
    tokens_file.write_text("{}", encoding="utf-8")
    decomposition = tmp_path / "analysis" / "decomposition.json"
    decomposition.write_text("{}", encoding="utf-8")
    component_dir = tmp_path / "components" / "card-001"
    component_dir.mkdir(parents=True)
    (component_dir / "source.png").write_bytes(b"x")
    analysis = tmp_path / "analysis" / "screenshot-analysis.json"
    analysis.write_text("{}", encoding="utf-8")

    updated = set_analysis_mode(tmp_path, "design")

    assert updated.analysis_mode == "DESIGN"
    assert updated.mode_confirmed is True
    assert updated.status == "analysis_ready"
    # Downstream stages were cleared and re-run is possible.
    assert "tokens" not in updated.pipeline.completed_stages
    assert "decompose" not in updated.pipeline.completed_stages
    assert "analyze" in updated.pipeline.completed_stages
    assert updated.components == []
    # Derived artifacts deleted; the raw analysis is deliberately kept.
    assert not tokens_file.exists()
    assert not decomposition.exists()
    assert not (tmp_path / "components").exists()
    assert analysis.exists()

    reloaded = load_project_manifest(tmp_path)
    assert reloaded.analysis_mode == "DESIGN"
    assert reloaded.pipeline.completed_stages == ["analyze"]
    assert reloaded.components == []


def test_same_mode_confirmation_keeps_downstream(tmp_path):
    save_project_manifest(
        tmp_path,
        create_project_manifest("demo", "original.png", 800, 600),
    )
    set_analysis_mode(tmp_path, "exact")
    record_stage(tmp_path, "tokens")
    upsert_component(tmp_path, "card-001", status="completed", stage="completed")
    tokens_file = tmp_path / "analysis" / "design-tokens.json"
    tokens_file.parent.mkdir(parents=True, exist_ok=True)
    tokens_file.write_text("{}", encoding="utf-8")

    updated = set_analysis_mode(tmp_path, "EXACT")

    assert "tokens" in updated.pipeline.completed_stages
    assert len(updated.components) == 1
    assert tokens_file.exists()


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
