import pytest
from PIL import Image

from screenshot_to_ui.core.manifest import load_project_manifest
from screenshot_to_ui.core.project import PROJECT_DIRS, create_project


def _screenshot(tmp_path, size=(1440, 900)):
    source = tmp_path / "shot.png"
    Image.new("RGB", size, "white").save(source)
    return source


def test_create_project_uses_canonical_structure(tmp_path):
    project = create_project(
        tmp_path / "projects", "dashboard-001", _screenshot(tmp_path)
    )

    for directory in PROJECT_DIRS:
        assert (project / directory).is_dir(), directory
    assert (project / "manifest.json").is_file()
    assert (project / "source" / "original.png").is_file()
    assert (project / "logs" / "events.jsonl").is_file()
    assert (project / "logs" / "pipeline.jsonl").is_file()

    manifest = load_project_manifest(project)
    assert manifest.project_id == "dashboard-001"
    assert manifest.source.width == 1440
    assert manifest.source.height == 900
    assert manifest.analysis_mode is None
    assert manifest.mode_confirmed is False
    assert manifest.pipeline.current_stage == "created"


def test_create_project_rejects_duplicate(tmp_path):
    source = _screenshot(tmp_path)
    projects = tmp_path / "projects"
    create_project(projects, "dashboard-001", source)
    with pytest.raises(FileExistsError):
        create_project(projects, "dashboard-001", source)


def test_create_project_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        create_project(tmp_path / "projects", "../escape", _screenshot(tmp_path))


def test_create_project_with_preset_mode(tmp_path):
    project = create_project(
        tmp_path / "projects",
        "preset-001",
        _screenshot(tmp_path),
        analysis_mode="exact",
    )
    manifest = load_project_manifest(project)
    assert manifest.analysis_mode == "EXACT"
    assert manifest.mode_confirmed is True


def test_create_project_reads_mode_from_config(tmp_path, monkeypatch):
    import screenshot_to_ui.core.project as project_module

    monkeypatch.setattr(
        project_module,
        "app_config",
        lambda root=None: {
            "analysis_mode": "design",
            "design_system": {"grid_unit": 4},
        },
    )
    project = create_project(tmp_path / "projects", "config-001", _screenshot(tmp_path))
    manifest = load_project_manifest(project)
    assert manifest.analysis_mode == "DESIGN"
    assert manifest.mode_confirmed is True
    assert manifest.design_system.grid_unit == 4


def test_create_project_rejects_invalid_preset(tmp_path):
    with pytest.raises(ValueError):
        create_project(
            tmp_path / "projects",
            "bad-mode",
            _screenshot(tmp_path),
            analysis_mode="FREE",
        )
