"""Deterministic component preview rendering (SVG -> PNG)."""

from __future__ import annotations

import json
from pathlib import Path

from screenshot_to_ui.svg.renderer import render_svg


def component_size(component: dict) -> tuple[int, int]:
    """Return the component's local size from its source layout bounds."""
    bounds = component.get("source_layout_bounds") or []
    if len(bounds) != 4:
        raise ValueError(f"Component {component.get('id')!r} has no layout bounds")
    return round(bounds[2]), round(bounds[3])


def render_component_preview(component_dir: Path) -> Path:
    """Render ``component.svg`` next to it as ``preview.png``.

    The preview is sized from the component's local layout bounds so it can be
    compared one-to-one with the cropped ``source.png``.
    """
    metadata_file = component_dir / "component.json"
    svg_file = component_dir / "component.svg"
    if not metadata_file.is_file():
        raise FileNotFoundError(metadata_file)
    if not svg_file.is_file():
        raise FileNotFoundError(svg_file)

    component = json.loads(metadata_file.read_text(encoding="utf-8"))
    width, height = component_size(component)
    output = component_dir / "preview.png"
    render_svg(svg_file, output, width=width, height=height)

    files = component.setdefault("files", {})
    files["svg"] = "component.svg"
    files["preview"] = "preview.png"
    metadata_file.write_text(
        json.dumps(component, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return output
