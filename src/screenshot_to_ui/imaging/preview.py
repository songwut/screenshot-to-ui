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
    canvas_width, canvas_height = canvas.size
    canvas_area = max(1, canvas_width * canvas_height)
    width = max(2, round(min(canvas.size) / 500))

    rects: list[tuple[int, int, int, int, tuple[int, int, int], str]] = []
    for spec in components:
        bounds = _bounds(spec)
        if not bounds:
            continue
        x, y, w, h = bounds
        # Clamp to the canvas so oversized bounds never clip off the edge.
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(canvas_width, x + w)
        y1 = min(canvas_height, y + h)
        if x1 <= x0 or y1 <= y0:
            continue
        color = PALETTE.get(str(spec.get("type", "other")), (255, 80, 80))
        area = (x1 - x0) * (y1 - y0)
        if area >= 0.5 * canvas_area:
            # Full-canvas region: a thin outline is all it needs.
            draw.rectangle([x0, y0, x1, y1], outline=color, width=1)
        else:
            draw.rectangle([x0, y0, x1, y1], outline=color, width=width)
        rects.append((x0, y0, x1, y1, color, str(spec.get("id", ""))))

    # Place id labels, shifting down to avoid the top-left pile-up.
    placed: list[tuple[int, int, int, int]] = []
    for x0, y0, x1, y1, color, label in rects:
        if not label:
            continue
        left, top, right, bottom = draw.textbbox((0, 0), label)
        label_w = right - left
        label_h = bottom - top
        lx = x1 + 2
        if lx + label_w > canvas_width:
            lx = max(0, x0 - label_w - 2)
        ly = max(0, min(y0, canvas_height - label_h - 2))
        for _ in range(50):
            overlaps = any(
                lx < px1 and lx + label_w > px0 and ly < py1 and ly + label_h > py0
                for px0, py0, px1, py1 in placed
            )
            if not overlaps:
                break
            if ly + label_h + label_h > canvas_height:
                break
            ly += label_h + 2
        placed.append((lx, ly, lx + label_w, ly + label_h))
        draw.text((lx, ly), label, fill=color)

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return output
