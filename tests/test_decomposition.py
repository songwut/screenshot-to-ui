"""Tests for the decomposition geometry validator (special items 5 & 6)."""

from screenshot_to_ui.core.decomposition import validate_decomposition_geometry


def _component(
    id: str,
    x: int = 0,
    y: int = 0,
    width: int = 100,
    height: int = 100,
    parent_id: str | None = None,
    children: list[str] | None = None,
    normalized: list[float] | None = None,
    visual: list[float] | None = None,
    crop: list[float] | None = None,
) -> dict:
    document: dict = {
        "id": id,
        "source_layout_bounds": [x, y, width, height],
        "parent_id": parent_id,
        "children": children or [],
    }
    if normalized is not None:
        document["normalized_layout_bounds"] = normalized
    if visual is not None:
        document["source_visual_bounds"] = visual
    if crop is not None:
        document["source_crop_bounds"] = crop
    return document


def _document(*components: dict) -> dict:
    return {"canvas": [1600, 1200], "components": list(components)}


def test_valid_hierarchy_passes():
    document = _document(
        _component("card", x=100, y=100, width=400, height=300, children=["title"]),
        _component(
            "title", x=150, y=150, width=100, height=40, parent_id="card"
        ),
    )
    assert validate_decomposition_geometry(document, 1600, 1200) == []


def test_layout_outside_canvas_is_rejected():
    # Item 5: geometry must use the original image's own pixel coordinates.
    document = _document(
        _component("card", x=1200, y=1100, width=600, height=200),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("outside the 1600x1200 canvas" in e for e in errors)


def test_visual_bounds_must_contain_layout():
    document = _document(
        _component(
            "icon",
            x=100,
            y=100,
            width=50,
            height=50,
            visual=[120, 120, 30, 30],  # smaller than the layout box
        ),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("does not contain" in e for e in errors)


def test_crop_outside_canvas_is_rejected():
    document = _document(
        _component(
            "card", x=0, y=0, width=100, height=100, crop=[1500, 1150, 200, 200]
        ),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("outside the 1600x1200 canvas" in e for e in errors)


def test_normalized_bounds_outside_unit_range():
    document = _document(
        _component(
            "card",
            x=100,
            y=100,
            width=400,
            height=300,
            normalized=[0.0625, 0.0833, 0.25, 0.3],
        ),
    )
    assert validate_decomposition_geometry(document, 1600, 1200) == []

    document["components"][0]["normalized_layout_bounds"] = [1.5, 0.0, 0.25, 0.3]
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("outside [0, 1]" in e for e in errors)


def test_child_outside_parent_bounds():
    # Item 6: a child's layout box must lie inside its parent's layout box.
    document = _document(
        _component("card", x=100, y=100, width=200, height=200, children=["btn"]),
        _component("btn", x=350, y=120, width=60, height=30, parent_id="card"),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("outside parent" in e for e in errors)


def test_parent_child_referential_mismatch():
    # Child points at parent, but the parent does not list it in children.
    document = _document(
        _component("card", x=100, y=100, width=200, height=200),
        _component("btn", x=150, y=150, width=50, height=20, parent_id="card"),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("does not list it in children" in e for e in errors)


def test_unknown_parent_is_rejected():
    document = _document(
        _component("btn", x=100, y=100, width=50, height=20, parent_id="ghost"),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("not a component" in e for e in errors)


def test_self_reference_is_rejected():
    document = _document(
        _component(
            "card", x=100, y=100, width=200, height=200, parent_id="card", children=["card"]
        ),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("cannot reference itself" in e for e in errors)
    assert any("cannot contain itself" in e for e in errors)


def test_cycle_in_parent_graph_is_reported():
    document = _document(
        _component("a", x=0, y=0, width=100, height=100, parent_id="b"),
        _component("b", x=10, y=10, width=80, height=80, parent_id="a"),
    )
    errors = validate_decomposition_geometry(document, 1600, 1200)
    assert any("cycle in parent graph" in e for e in errors)


def test_dag_with_multiple_parents_per_children_is_fine():
    # Shared children (one parent) and a tree are fine; two roots is fine too.
    document = _document(
        _component("header", x=0, y=0, width=1600, height=80),
        _component(
            "sidebar", x=0, y=80, width=240, height=1120, children=["logo"]
        ),
        _component("logo", x=40, y=120, width=60, height=60, parent_id="sidebar"),
        _component("content", x=240, y=80, width=1360, height=1120),
    )
    assert validate_decomposition_geometry(document, 1600, 1200) == []
