"""Deterministic geometry calculations for refinement.

All coordinates are in the **original-image** coordinate system (top-left = 0,0)
as ``[x, y, width, height]`` lists.  No LLM — pure Python math.
"""

from __future__ import annotations

from dataclasses import dataclass

from screenshot_to_ui.imaging.detector import CVCandidate
from screenshot_to_ui.providers.ocr.base import OCRText


@dataclass(frozen=True, slots=True)
class Bounds:
    """A bounding box as [x, y, width, height]."""

    x: float
    y: float
    width: float
    height: float

    @classmethod
    def from_list(cls, lst: list[float]) -> Bounds:
        return cls(lst[0], lst[1], lst[2], lst[3])

    def to_list(self) -> list[float]:
        return [self.x, self.y, self.width, self.height]

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def aspect_ratio(self) -> float:
        return self.width / max(self.height, 1e-9)

    @property
    def center_x(self) -> float:
        return self.x + self.width / 2

    @property
    def center_y(self) -> float:
        return self.y + self.height / 2


def compute_iou(a: Bounds, b: Bounds) -> float:
    """Intersection-over-Union between two bounding boxes."""
    ax1, ay1 = a.x, a.y
    ax2, ay2 = a.x + a.width, a.y + a.height
    bx1, by1 = b.x, b.y
    bx2, by2 = b.x + b.width, b.y + b.height

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)

    inter_w = max(0, ix2 - ix1)
    inter_h = max(0, iy2 - iy1)
    intersection = inter_w * inter_h

    union = a.area + b.area - intersection
    if union <= 0:
        return 0.0
    return intersection / union


def center_distance(a: Bounds, b: Bounds) -> float:
    """Euclidean distance between box centers."""
    dx = a.center_x - b.center_x
    dy = a.center_y - b.center_y
    return (dx**2 + dy**2) ** 0.5


def compute_union(boxes: list[Bounds]) -> Bounds:
    """Compute the bounding box that encloses all input boxes."""
    if not boxes:
        return Bounds(0, 0, 0, 0)
    xs = [b.x for b in boxes]
    ys = [b.y for b in boxes]
    xe = [b.x + b.width for b in boxes]
    ye = [b.y + b.height for b in boxes]
    return Bounds(
        x=min(xs),
        y=min(ys),
        width=max(xe) - min(xs),
        height=max(ye) - min(ys),
    )


def clamp_in_image(
    box: Bounds, image_width: int, image_height: int
) -> Bounds:
    """Clamp a bounding box to stay inside the image boundaries."""
    return Bounds(
        x=max(0, box.x),
        y=max(0, box.y),
        width=max(0, min(box.width, image_width - box.x)),
        height=max(0, min(box.height, image_height - box.y)),
    )


def apply_margin(
    box: Bounds, margin_pixels: int, image_width: int, image_height: int
) -> Bounds:
    """Expand a bounding box by *margin_pixels* on each side, clamped in image."""
    expanded = Bounds(
        x=box.x - margin_pixels,
        y=box.y - margin_pixels,
        width=box.width + 2 * margin_pixels,
        height=box.height + 2 * margin_pixels,
    )
    return clamp_in_image(expanded, image_width, image_height)


def scale_bounds(
    box: Bounds, scale: float
) -> Bounds:
    """Scale a bounding box by a factor (e.g. from resized → original image)."""
    return Bounds(
        x=box.x * scale,
        y=box.y * scale,
        width=box.width * scale,
        height=box.height * scale,
    )


def bounds_from_cv(candidate: CVCandidate) -> Bounds:
    return Bounds(
        x=candidate.x,
        y=candidate.y,
        width=candidate.width,
        height=candidate.height,
    )


def bounds_from_ocr(text: OCRText) -> Bounds:
    return Bounds(
        x=text.x,
        y=text.y,
        width=text.width,
        height=text.height,
    )


def normalise_bounds(
    box: Bounds, canvas_width: int, canvas_height: int
) -> list[float]:
    """Normalise to [0, 1] relative to canvas."""
    return [
        box.x / canvas_width,
        box.y / canvas_height,
        box.width / canvas_width,
        box.height / canvas_height,
    ]


def snap_to_grid(
    box: Bounds, grid_unit: int, image_width: int, image_height: int
) -> Bounds:
    """Snap a bounding box to the nearest grid unit multiples."""
    return Bounds(
        x=round(box.x / grid_unit) * grid_unit,
        y=round(box.y / grid_unit) * grid_unit,
        width=max(grid_unit, round(box.width / grid_unit) * grid_unit),
        height=max(grid_unit, round(box.height / grid_unit) * grid_unit),
    )


def text_iou(
    text_box: Bounds, candidate: CVCandidate, threshold: float = 0.5
) -> float:
    """Compute IoU between a text region and a visual candidate."""
    return compute_iou(text_box, bounds_from_cv(candidate))


def candidate_similarity(
    text_box: Bounds, candidate: CVCandidate
) -> dict[str, float]:
    """Multi-factor similarity score between a text region and a candidate.

    Returns a dict with: iou, center_dist_normalised, area_ratio, aspect_diff.
    """
    c_box = bounds_from_cv(candidate)
    denom = max(c_box.width, c_box.height) or 1  # avoid division by zero
    area_denom = max(text_box.area, c_box.area) or 1
    return {
        "iou": compute_iou(text_box, c_box),
        "center_dist_normalised": center_distance(text_box, c_box) / denom,
        "area_ratio": min(text_box.area, c_box.area) / area_denom,
        "aspect_diff": abs(text_box.aspect_ratio - candidate.aspect_ratio),
    }
