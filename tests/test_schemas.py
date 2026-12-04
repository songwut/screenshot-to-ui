import json

from PIL import Image

from screenshot_to_ui.config.loader import find_repo_root
from screenshot_to_ui.core.project import create_project
from screenshot_to_ui.validators.json_validator import (
    extract_json,
    validate_against_schema,
)


def _schema(name: str):
    return find_repo_root() / "schemas" / f"{name}.schema.json"


def test_created_manifest_matches_schema(tmp_path):
    source = tmp_path / "shot.png"
    Image.new("RGB", (320, 200), "white").save(source)
    project = create_project(tmp_path / "projects", "demo", source)

    data = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    assert validate_against_schema(data, _schema("manifest")) == []


def test_manifest_schema_rejects_bad_mode(tmp_path):
    source = tmp_path / "shot.png"
    Image.new("RGB", (320, 200), "white").save(source)
    project = create_project(tmp_path / "projects", "demo", source)

    data = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    data["analysis_mode"] = "FREE"
    errors = validate_against_schema(data, _schema("manifest"))
    assert any("analysis_mode" in error for error in errors)


def test_manifest_schema_rejects_missing_source(tmp_path):
    source = tmp_path / "shot.png"
    Image.new("RGB", (320, 200), "white").save(source)
    project = create_project(tmp_path / "projects", "demo", source)

    data = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    del data["source"]
    errors = validate_against_schema(data, _schema("manifest"))
    assert any("source" in error for error in errors)


def test_decomposition_schema_accepts_spec_example():
    component = {
        "id": "card-001",
        "name": "metric-card",
        "type": "card",
        "parent_id": None,
        "children": [],
        "source_layout_bounds": [0, 0, 300, 180],
        "source_visual_bounds": [0, 0, 300, 180],
        "source_crop_bounds": [0, 0, 308, 188],
        "normalized_layout_bounds": None,
        "normalized_visual_bounds": None,
        "z_index": 0,
        "dependencies": [],
        "needs_context": True,
        "generation_method": "svg-native",
        "confidence": 0.9,
    }
    assert (
        validate_against_schema({"components": [component]}, _schema("decomposition"))
        == []
    )


def test_extract_json_handles_fenced_output():
    raw = 'Here is the result:\n```json\n{"canvas": {"width": 10}}\n```\nDone.'
    assert extract_json(raw) == {"canvas": {"width": 10}}


def test_component_schema_accepts_crop_metadata():
    component = {
        "id": "card-001",
        "name": "metric-card",
        "type": "card",
        "parent_id": None,
        "source_layout_bounds": [10, 20, 300, 180],
        "source_visual_bounds": [10, 20, 300, 180],
        "source_crop_bounds": [10, 20, 300, 180],
        "normalized_layout_bounds": None,
        "normalized_visual_bounds": None,
        "z_index": 0,
        "dependencies": [],
        "needs_context": True,
        "generation_method": "svg-native",
        "status": "cropped",
        "files": {
            "source": "source.png",
            "context": "context.png",
            "svg": None,
            "preview": None,
        },
        "crop": {
            "source_origin": [0, 0],
            "component_origin_in_crop": [8, 8],
            "crop_width": 316,
            "crop_height": 196,
            "component_size": [300, 180],
            "padding": 8,
        },
    }
    assert validate_against_schema(component, _schema("component")) == []


def test_extract_json_rejects_prose():
    import pytest

    with pytest.raises(ValueError):
        extract_json("no document here")
