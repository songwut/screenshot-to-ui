"""Deterministic decomposition preview rendering."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from screenshot_to_ui.imaging.detector import CVCandidate
from screenshot_to_ui.providers.ocr.base import OCRText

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

# Detection preview colors (distinct from component palette).
CV_COLOR = (64, 160, 255)       # blue — OpenCV bounding boxes
OCR_COLOR = (255, 100, 100)     # red  — OCR text regions
COMBINED_BG = (40, 40, 50)      # dark bg for comparison view


def _bounds(spec: dict) -> list[int] | None:
    # Prefer layout_bounds (original image space) over visual/crop
    # (canvas space) so that boxes are drawn correctly on the source image.
    for key in ("source_layout_bounds", "source_visual_bounds", "source_crop_bounds"):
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


# ------------------------------------------------------------------
# Detection preview helpers (OpenCV + OCR)
# ------------------------------------------------------------------


def _clamp_rect(
    x: float, y: float, w: float, h: float, canvas_w: int, canvas_h: int
) -> tuple[int, int, int, int]:
    """Clamp a rectangle to the canvas, returning (x0, y0, x1, y1)."""
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = max(x0, min(canvas_w, int(x + w)))
    y1 = max(y0, min(canvas_h, int(y + h)))
    return x0, y0, x1, y1


def draw_opencv_preview(
    source: Path,
    candidates: list[CVCandidate],
    output: Path,
) -> Path:
    """Draw OpenCV detection bounding boxes over the source image.

    Each candidate gets a blue rectangle with its ``candidate_id`` label.
    """
    with Image.open(source) as original:
        canvas = original.convert("RGB").copy()

    draw = ImageDraw.Draw(canvas)
    canvas_width, canvas_height = canvas.size
    box_width = max(2, round(min(canvas.size) / 500))

    for cv in candidates:
        x0, y0, x1, y1 = _clamp_rect(cv.x, cv.y, cv.width, cv.height, canvas_width, canvas_height)
        draw.rectangle([x0, y0, x1, y1], outline=CV_COLOR, width=box_width)
        # Label.
        label = cv.candidate_id
        left, top, right, bottom = draw.textbbox((0, 0), label)
        label_w = right - left
        label_h = bottom - top
        lx = x1 + 2
        ly = y0
        if lx + label_w > canvas_width:
            lx = max(0, x0 - label_w - 2)
        if ly + label_h > canvas_height:
            ly = max(0, y0 - label_h - 2)
        draw.text((lx, ly), label, fill=CV_COLOR)

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return output


def draw_ocr_preview(
    source: Path,
    ocr_texts: list[OCRText],
    output: Path,
) -> Path:
    """Draw OCR text-region bounding boxes over the source image.

    Each detected text region gets a red rectangle with a short label.
    """
    with Image.open(source) as original:
        canvas = original.convert("RGB").copy()

    draw = ImageDraw.Draw(canvas)
    canvas_width, canvas_height = canvas.size
    box_width = max(1, round(min(canvas.size) / 800))

    for ocr in ocr_texts:
        x0, y0, x1, y1 = _clamp_rect(ocr.x, ocr.y, ocr.width, ocr.height, canvas_width, canvas_height)
        draw.rectangle([x0, y0, x1, y1], outline=OCR_COLOR, width=box_width)
        # Short label from the first few chars.
        label = ocr.text[:20].replace("\n", " ") if ocr.text else ""
        if label:
            left, top, right, bottom = draw.textbbox((0, 0), label)
            label_w = right - left
            label_h = bottom - top
            lx = x1 + 2
            ly = y0
            if lx + label_w > canvas_width:
                lx = max(0, x0 - label_w - 2)
            if ly + label_h > canvas_height:
                ly = max(0, y0 - label_h - 2)
            draw.text((lx, ly), label, fill=OCR_COLOR)

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return output


def draw_detection_comparison(
    source: Path,
    candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    output: Path,
) -> Path:
    """Draw a side-by-side comparison of OpenCV and OCR detection.

    Left half  = OpenCV bounding boxes (blue).
    Right half = OCR text regions (red).
    """
    with Image.open(source) as original:
        canvas = original.convert("RGB").copy()

    draw = ImageDraw.Draw(canvas)
    canvas_width, canvas_height = canvas.size
    half = canvas_width // 2
    box_width_cv = max(2, round(min(canvas.size) / 500))
    box_width_ocr = max(1, round(min(canvas.size) / 800))

    # Draw OpenCV candidates on the left half.
    for cv in candidates:
        x0 = max(0, int(cv.x))
        y0 = max(0, int(cv.y))
        x1 = min(half, int(cv.x + cv.width))
        y1 = min(canvas_height, int(cv.y + cv.height))
        if x1 > x0 and y1 > y0:
            draw.rectangle([x0, y0, x1, y1], outline=CV_COLOR, width=box_width_cv)
            label = cv.candidate_id
            left, top, right, bottom = draw.textbbox((0, 0), label)
            label_w = right - left
            label_h = bottom - top
            lx = min(x1 + 2, half - label_w - 2)
            ly = max(0, min(y0, canvas_height - label_h - 2))
            draw.text((lx, ly), label, fill=CV_COLOR)

    # Draw OCR texts on the right half.
    for ocr in ocr_texts:
        x0 = max(half, int(ocr.x))
        y0 = max(0, int(ocr.y))
        x1 = min(canvas_width, int(ocr.x + ocr.width))
        y1 = min(canvas_height, int(ocr.y + ocr.height))
        if x1 > x0 and y1 > y0:
            draw.rectangle([x0, y0, x1, y1], outline=OCR_COLOR, width=box_width_ocr)
            label = ocr.text[:20].replace("\n", " ") if ocr.text else ""
            if label:
                left, top, right, bottom = draw.textbbox((0, 0), label)
                label_w = right - left
                label_h = bottom - top
                lx = min(x1 + 2, canvas_width - label_w - 2)
                ly = max(0, min(y0, canvas_height - label_h - 2))
                draw.text((lx, ly), label, fill=OCR_COLOR)

    # Divider line.
    draw.line([(half, 0), (half, canvas_height)], fill=(255, 255, 0), width=2)

    # Labels.
    fw = max(12, canvas_height // 40)
    draw.text((8, 4), "OpenCV", fill=CV_COLOR)
    draw.text((half + 8, 4), "OCR", fill=OCR_COLOR)

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return output
