import json
from pathlib import Path

import pytest
from PIL import Image

from screenshot_to_ui.core.manifest import load_project_manifest, upsert_component
from screenshot_to_ui.core.project import create_project
from screenshot_to_ui.svg.assembler import AssemblyError, assemble_project
from screenshot_to_ui.svg.preview import component_size, render_component_preview


def make_project(tmp_path) -> Path:
    source = tmp_path / "input.png"
    Image.new("RGB", (200, 120), "white").save(source)
    return create_project(tmp_path / "projects", "demo", source, analysis_mode="hybrid")


def add_component(
    project: Path,
    component_id: str,
    bounds: list[int],
    svg: str,
    z_index: int = 0,
    dependencies: list[str] | None = None,
) -> Path:
    component_dir = project / "components" / component_id
    component_dir.mkdir(parents=True, exist_ok=True)
    (component_dir / "source.png").write_bytes(b"fake")
    (component_dir / "component.svg").write_text(svg, encoding="utf-8")
    component = {
        "id": component_id,
        "name": component_id,
        "type": "card",
        "source_layout_bounds": bounds,
        "source_visual_bounds": bounds,
        "source_crop_bounds": bounds,
        "parent_id": None,
        "z_index": z_index,
        "dependencies": dependencies or [],
        "needs_context": False,
        "generation_method": "svg-native",
        "status": "generated",
        "files": {"source": "source.png", "svg": "component.svg"},
    }
    (component_dir / "component.json").write_text(
        json.dumps(component, indent=2), encoding="utf-8"
    )
    upsert_component(
        project,
        component_id,
        status="in_progress",
        stage="validating",
        files=["source.png", "component.svg"],
        depends_on=dependencies or [],
    )
    return component_dir


def svg(width: int, height: int, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}">{body}</svg>'
    )


def test_assembly_translates_and_namespaces_ids(tmp_path):
    project = make_project(tmp_path)
    add_component(
        project,
        "header-001",
        [0, 0, 200, 40],
        svg(
            200,
            40,
            '<defs><linearGradient id="paint"/></defs>'
            '<rect id="bg" width="200" height="40" fill="url(#paint)"/>',
        ),
        z_index=0,
    )
    add_component(
        project,
        "card-001",
        [20, 50, 100, 60],
        svg(100, 60, '<rect id="bg" width="100" height="60"/>'),
        z_index=1,
        dependencies=["header-001"],
    )

    report = assemble_project(project, render=False)

    assert report["assembled"] is True
    output = project / "output" / "assembled.svg"
    text = output.read_text(encoding="utf-8")
    assert 'transform="translate(20 50)"' in text
    assert 'data-component="card-001"' in text
    assert 'id="card-001__bg"' in text
    assert 'url(#header-001__paint)' in text
    # z_index 0 is written before z_index 1
    assert text.index("header-001") < text.index("card-001")
    assert "No component preview" not in text


def test_assembly_blocks_invalid_component(tmp_path):
    project = make_project(tmp_path)
    add_component(
        project,
        "bad-001",
        [0, 0, 40, 40],
        svg(40, 40, "<script>alert(1)</script>"),
    )

    with pytest.raises(AssemblyError) as error:
        assemble_project(project, render=False)

    assert "bad-001" in str(error.value)
    assert not (project / "output" / "assembled.svg").exists()
    report = json.loads(
        (project / "qa" / "assembly-report.json").read_text(encoding="utf-8")
    )
    assert report["assembled"] is False
    assert report["components"][0]["valid"] is False


def test_assembly_blocks_wrong_viewbox(tmp_path):
    project = make_project(tmp_path)
    add_component(project, "card-001", [0, 0, 100, 50], svg(80, 50, "<rect/>"))

    with pytest.raises(AssemblyError):
        assemble_project(project, render=False)


def test_assembly_blocks_missing_dependency(tmp_path):
    project = make_project(tmp_path)
    add_component(
        project,
        "card-001",
        [0, 0, 40, 40],
        svg(40, 40, "<rect/>"),
        dependencies=["ghost-001"],
    )

    with pytest.raises(AssemblyError):
        assemble_project(project, render=False)


def test_component_preview_renders_and_records_file(tmp_path):
    project = make_project(tmp_path)
    component_dir = add_component(
        project, "card-001", [0, 0, 40, 20], svg(40, 20, '<rect width="40" height="20"/>')
    )

    output = render_component_preview(component_dir)

    assert output == component_dir / "preview.png"
    assert output.exists()
    with Image.open(output) as image:
        assert image.size == (40, 20)
    metadata = json.loads(
        (component_dir / "component.json").read_text(encoding="utf-8")
    )
    assert metadata["files"]["preview"] == "preview.png"


def test_component_size_requires_bounds():
    with pytest.raises(ValueError):
        component_size({"id": "x"})


def test_manifest_records_assembly_stage(tmp_path):
    project = make_project(tmp_path)
    add_component(project, "card-001", [0, 0, 40, 40], svg(40, 40, "<rect/>"))
    assemble_project(project, render=False)
    manifest = load_project_manifest(project)
    assert "assemble" in manifest.pipeline.completed_stages
