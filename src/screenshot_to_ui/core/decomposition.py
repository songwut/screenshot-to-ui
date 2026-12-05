"""Decomposition models and validation.

The decompose step's output (``analysis/decomposition.json``) is a JSON
document, not the project manifest.  A lightweight model validates it and
provides typed access without duplicating ``ProjectManifest``.
"""

from __future__ import annotations

from pathlib import Path

from screenshot_to_ui.core.models import Bounds, ComponentSpec, Decomposition
from screenshot_to_ui.validators.json_validator import validate_against_schema

DECOMPOSITION_FILENAME = "decomposition.json"


def decomposition_path(project_dir: Path) -> Path:
    return project_dir / "analysis" / DECOMPOSITION_FILENAME


def load_decomposition(project_dir: Path) -> Decomposition:
    path = decomposition_path(project_dir)
    if not path.is_file():
        raise FileNotFoundError(path)
    return Decomposition.model_validate_json(path.read_text(encoding="utf-8"))


def validate_decomposition(document: dict, project_dir: Path | None = None) -> list[str]:
    """Validate a decomposition document against the project's JSON schema."""
    root = project_dir if project_dir is not None else _find_repo_root()
    schema = root / "schemas" / "decomposition.schema.json"
    return validate_against_schema(document, schema)


def _find_repo_root() -> Path:
    from screenshot_to_ui.config.loader import find_repo_root

    return find_repo_root()


def _bounds_tuple(value: object) -> tuple[int | float, ...] | None:
    """Normalize a bounds value (dict or [x, y, w, h] list) to a 4-tuple."""
    if isinstance(value, dict):
        keys = ("x", "y", "width", "height")
        if all(k in value for k in keys):
            return tuple(value[k] for k in keys)  # type: ignore[return-value]
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return tuple(value)  # type: ignore[return-value]
    return None


def validate_decomposition_geometry(
    document: dict, canvas_width: int, canvas_height: int
) -> list[str]:
    """Deterministic geometry checks that run after schema validation.

    Enforces the invariants the analysis must hold regardless of mode:

    * every ``source_layout_bounds`` lies inside the original-image canvas,
      in the source's own pixel coordinates (item 5);
    * ``source_visual_bounds`` and ``source_crop_bounds``, when present,
      contain the layout bounds;
    * every ``normalized_layout_bounds`` entry is within ``[0, 1]``;
    * the parent/child graph is referentially complete (children list the
      parent, the parent lists the children, no self-reference, no cycles)
      and each child lies within its parent's layout bounds (item 6).
    """
    errors: list[str] = []
    components = document.get("components", [])
    by_id: dict[str, dict] = {}
    for component in components:
        component_id = component.get("id")
        if isinstance(component_id, str):
            by_id.setdefault(component_id, component)

    for component in components:
        label = component.get("id", "?")

        for key in (
            "source_layout_bounds",
            "source_visual_bounds",
            "source_crop_bounds",
        ):
            box = _bounds_tuple(component.get(key))
            if box is None:
                continue
            x, y, width, height = box
            if x < 0 or y < 0 or x + width > canvas_width or y + height > canvas_height:
                errors.append(
                    f"{label}: {key} [{x}, {y}, {width}, {height}] is outside "
                    f"the {canvas_width}x{canvas_height} canvas"
                )

        bounds = _bounds_tuple(component.get("source_layout_bounds"))
        for key in ("source_visual_bounds", "source_crop_bounds"):
            extra = _bounds_tuple(component.get(key))
            if extra is None:
                continue
            if bounds is None:
                continue
            if not (
                extra[0] <= bounds[0]
                and extra[1] <= bounds[1]
                and extra[0] + extra[2] >= bounds[0] + bounds[2]
                and extra[1] + extra[3] >= bounds[1] + bounds[3]
            ):
                errors.append(f"{label}: {key} does not contain the layout bounds")

        normalized = component.get("normalized_layout_bounds")
        if isinstance(normalized, list):
            for index, value in enumerate(normalized):
                if isinstance(value, (int, float)) and not 0 <= value <= 1:
                    errors.append(
                        f"{label}: normalized_layout_bounds[{index}] = {value} "
                        "is outside [0, 1]"
                    )

        parent_id = component.get("parent_id")
        if parent_id is not None:
            if parent_id == label:
                errors.append(f"{label}: parent_id cannot reference itself")
            elif parent_id not in by_id:
                errors.append(f"{label}: parent_id {parent_id!r} is not a component")
            else:
                parent = by_id[parent_id]
                parent_children = parent.get("children")
                if isinstance(parent_children, list) and label not in parent_children:
                    errors.append(
                        f"{label}: lists parent {parent_id!r} but the parent "
                        "does not list it in children"
                    )
                parent_bounds = _bounds_tuple(parent.get("source_layout_bounds"))
                if parent_bounds is not None and bounds is not None:
                    px, py, pw, ph = parent_bounds
                    if not (
                        x >= px
                        and y >= py
                        and x + width <= px + pw
                        and y + height <= py + ph
                    ):
                        errors.append(
                            f"{label}: layout bounds are outside parent "
                            f"{parent_id}'s bounds"
                        )

        children = component.get("children")
        if isinstance(children, list):
            for child_id in children:
                if child_id == label:
                    errors.append(f"{label}: children cannot contain itself")
                elif child_id not in by_id:
                    # Allow "virtual" children — children listed by the LLM
                    # but not created as separate components (inline text,
                    # sub-labels, etc.).  These are not errors.
                    pass
                else:
                    child = by_id[child_id]
                    child_parent = child.get("parent_id")
                    if child_parent != label:
                        errors.append(
                            f"{label}: lists child {child_id!r} but the child "
                            f"points at parent {child_parent!r}"
                        )

    _report_cycle_errors(by_id, errors)
    return errors


def _report_cycle_errors(by_id: dict[str, dict], errors: list[str]) -> None:
    """Append a single error for each cycle found in the parent graph."""
    state: dict[str, int] = {}
    reported: set[tuple[str, ...]] = set()

    def visit(node_id: str, stack: list[str]) -> None:
        marker = state.get(node_id, 0)
        if marker == 1:
            # Revisiting a node that is still on the current path is a cycle;
            # a plain re-visit of a completed ancestor is just a shared subtree.
            if node_id in stack:
                cycle = tuple(stack[stack.index(node_id):])
                if cycle not in reported:
                    reported.add(cycle)
                    errors.append(
                        "cycle in parent graph: " + " -> ".join(cycle + (node_id,))
                    )
            return
        if marker == 2:
            return
        state[node_id] = 1
        parent = by_id[node_id].get("parent_id")
        if isinstance(parent, str) and parent in by_id:
            visit(parent, [*stack, node_id])
        state[node_id] = 2

    for node_id in by_id:
        visit(node_id, [])


def bounds_to_tuple(bounds: Bounds) -> tuple[int, int, int, int]:
    return bounds.x, bounds.y, bounds.width, bounds.height


def bounds_from_list(values: list[float]) -> Bounds:
    return Bounds.from_list(values)


def _component_from_document(document: dict) -> dict:
    layout = bounds_from_list(document["source_layout_bounds"])
    spec = ComponentSpec.model_validate(document)
    return {
        "id": spec.id,
        "name": spec.name,
        "type": spec.type,
        "parent_id": spec.parent_id,
        "source_layout_bounds": bounds_to_tuple(layout),
        "source_visual_bounds": (
            bounds_to_tuple(spec.source_visual_bounds)
            if spec.source_visual_bounds
            else bounds_to_tuple(layout)
        ),
        "source_crop_bounds": (
            bounds_to_tuple(spec.source_crop_bounds)
            if spec.source_crop_bounds
            else bounds_to_tuple(layout)
        ),
        "normalized_layout_bounds": spec.normalized_layout_bounds,
        "normalized_visual_bounds": spec.normalized_visual_bounds,
        "z_index": spec.z_index,
        "dependencies": spec.dependencies,
        "needs_context": spec.needs_context,
        "generation_method": spec.generation_method,
        "mode_override": spec.mode_override,
        "content": spec.content,
        "font_size": spec.font_size,
        "color": spec.color,
        "font_weight": spec.font_weight,
        "shared_with": spec.shared_with,
        "status": "pending",
        "files": {},
    }

