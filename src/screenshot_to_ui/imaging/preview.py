"""Deterministic decomposition preview rendering."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

PALETTE = {
    "region": (64, 160, 255),
    "container": (64, 160, 255),
    "card": (255, 170, 40),
    "button": (80, 200, 120),
    "text": (230, 90, 90),
    "icon": (180, 100, 220),
    "chart": (40, 200, 210),
    "image": (130, 200, 90),
}


def _bounds(spec: dict) -> list[int] | None:
    for key in ("source_crop_bounds", "source_visual_bounds", "source_layout_bounds"):
        value = spec.get(key)
        if isinstance(value, list) and len(value) == 4:
            return [int(v) for v in value]
    return None


def draw_decomposition_preview(
    source: Path, components: list[dict], output: Path
) -> Path:
    """Draw each component's box and id over a copy of the source screenshot."""
    with Image.open(source) as original:
        canvas = original.convert("RGB").copy()

    draw = ImageDraw.Draw(canvas)
    width = max(2, round(min(canvas.size) / 500))

    for spec in components:
        bounds = _bounds(spec)
        if not bounds:
            continue
        x, y, w, h = bounds
        color = PALETTE.get(str(spec.get("type", "other")), (255, 80, 80))
        draw.rectangle([x, y, x + w, y + h], outline=color, width=width)
        label = str(spec.get("id", ""))
        if label:
            text_y = y + width + 1 if y + 14 < canvas.height else max(0, y - 13)
            draw.text((x + width + 1, text_y), label, fill=color)

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return output
