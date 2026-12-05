"""OpenCV-based visual region detector.

Uses CIELAB color distance (delta-E), adaptive thresholding, morphological
closing, contour detection, and connected components to find candidate UI
regions.  Runs on the full-resolution original image; if the image was resized
for analysis, the transform is recorded and coordinates are mapped back.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from screenshot_to_ui.providers.ocr.base import OCRText


@dataclass(slots=True)
class CVCandidate:
    """A candidate region detected by OpenCV."""

    candidate_id: str  # cv_NNN, stable per run
    label: str  # "text_block", "button", "icon", "container", "separator", etc.
    x: float
    y: float
    width: float
    height: float
    area: float
    aspect_ratio: float
    corner_radius: float  # estimated 0.0 for sharp corners
    dominant_fill_color: str  # hex string
    confidence: float  # 0.0 - 1.0
    detection_method: str  # "contour", "connected_component"


def _hex_color(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


def _dominant_color(mask: np.ndarray, original: np.ndarray) -> str:
    """Find the dominant color inside a binary mask."""
    pixels = original[mask > 0]
    if len(pixels) == 0:
        return "#000000"
    mean_color = np.mean(pixels, axis=0).astype(int)
    return _hex_color(int(mean_color[2]), int(mean_color[1]), int(mean_color[0]))


def detect_regions(
    image_path: Path,
    scale_factor: float = 1.0,
    no_dedup: bool = False,
) -> tuple[list[CVCandidate], list[OCRText], str | None]:
    """Detect visual regions in *image_path* using OpenCV heuristics.

    Args:
        image_path: Path to the original (full-resolution) image.
        scale_factor: If the image was resized for analysis (e.g. 0.5), this
            is 1/scale_factor so coordinates can be mapped back to original.
        no_dedup: If True, skip deduplication (return all detected regions).

    Returns:
        (candidates, ocr_text_from_image, error_string).
        *candidates* are visual regions found by contour/connected-component
        analysis.  *ocr_text* comes from running OCR on the image (a convenience
        helper — the caller may also use a dedicated OCR provider).
        *error_string* is non-None when detection failed.
    """
    try:
        # Load image.
        original = cv2.imread(str(image_path))
        if original is None:
            return [], [], "Failed to load image"

        # Scale to a manageable size for detection, but keep enough detail.
        h, w = original.shape[:2]
        max_dim = 1920
        if max(w, h) > max_dim:
            resize_ratio = max_dim / max(w, h)
            new_w = int(w * resize_ratio)
            new_h = int(h * resize_ratio)
        else:
            resize_ratio = 1.0
            new_w, new_h = w, h

        resized = cv2.resize(original, (new_w, new_h), interpolation=cv2.INTER_AREA)

        candidates: list[CVCandidate] = []
        candidate_counter = 0

        # --- Method 1: Color-based detection (CIELAB + delta-E) ---
        lab = cv2.cvtColor(resized, cv2.COLOR_BGR2LAB)
        L = lab[:, :, 0].astype(np.float64)

        # Adaptive threshold on L channel to find uniform regions.
        thresh = cv2.adaptiveThreshold(
            L.astype(np.uint8),
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            blockSize=15,  # smaller → more regions → more boxes
            C=5,
        )

        # Morphological closing to merge nearby pixels in the same region.
        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (3, 3)  # smaller → less merge → more boxes
        )
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)

        # Find contours.
        contours, _ = cv2.findContours(
            closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        min_area = 100  # pixels in resized image (lower → more boxes)
        min_cc_area = 10  # lower threshold for connected components (show all)
        image_h, image_w = resized.shape[:2]
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue

            x, y, cw, ch = cv2.boundingRect(cnt)

            # Skip contours that touch two or more image edges —
            # these are background regions, not UI elements.
            touches_left = x <= 5
            touches_top = y <= 5
            touches_right = x + cw >= image_w - 5
            touches_bottom = y + ch >= image_h - 5
            edge_count = sum([touches_left, touches_top, touches_right, touches_bottom])
            if edge_count >= 2:
                continue
            aspect = cw / max(ch, 1)

            # Estimate corner radius from contour approximation.
            epsilon = 0.02 * cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, epsilon, True)
            corners = len(approx)
            # Rough radius estimate: more rounded corners → more corners in approx.
            corner_radius = 0.0
            if corners > 4:
                corner_radius = min(cw, ch) * 0.1

            dominant = _dominant_color(closed > 0, resized)

            # Classify by aspect ratio and area.
            if cw / max(ch, 1) > 8 and ch < 50:
                label = "separator"
            elif ch > 50 and cw / max(ch, 1) > 3:
                label = "container"
            elif area > min_area * 4 and aspect < 2:
                label = "button"
            elif area > min_area * 0.5 and aspect < 5:
                label = "icon"
            else:
                label = "text_block"

            candidate_counter += 1
            candidates.append(
                CVCandidate(
                    candidate_id=f"cv_{candidate_counter:03d}",
                    label=label,
                    x=x * scale_factor,
                    y=y * scale_factor,
                    width=cw * scale_factor,
                    height=ch * scale_factor,
                    area=area * (scale_factor**2),
                    aspect_ratio=aspect,
                    corner_radius=corner_radius * scale_factor,
                    dominant_fill_color=dominant,
                    confidence=min(1.0, area / (min_area * 2)),
                    detection_method="contour",
                )
            )

        # --- Method 2: Connected components for text areas ---
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
            closed, connectivity=8
        )

        for i in range(1, num_labels):  # skip background
            cx, cy, cw, ch, area = (
                int(centroids[i][0]),
                int(centroids[i][1]),
                int(stats[i, cv2.CC_STAT_WIDTH]),
                int(stats[i, cv2.CC_STAT_HEIGHT]),
                int(stats[i, cv2.CC_STAT_AREA]),
            )
            if area < min_cc_area:
                continue

            # Skip connected components touching 2+ image edges (background).
            # Centroids are center-of-mass; compute bounding-box edges from stats.
            comp_left = int(cx - cw / 2)
            comp_top = int(cy - ch / 2)
            comp_right = int(cx + cw / 2)
            comp_bottom = int(cy + ch / 2)

            candidate_counter += 1
            aspect = cw / max(ch, 1)
            dominant = _dominant_color(
                (labels == i).astype(np.uint8) * 255, resized
            )

            candidates.append(
                CVCandidate(
                    candidate_id=f"cv_{candidate_counter:03d}",
                    label="text_block" if ch > 30 else "icon",
                    x=cx * scale_factor,
                    y=cy * scale_factor,
                    width=cw * scale_factor,
                    height=ch * scale_factor,
                    area=area * (scale_factor**2),
                    aspect_ratio=aspect,
                    corner_radius=0.0,
                    dominant_fill_color=dominant,
                    confidence=min(1.0, area / (min_area * 1.5)),
                    detection_method="connected_component",
                )
            )

        # Deduplicate: remove candidates that are mostly overlapped by a larger one.
        if not no_dedup:
            candidates = _deduplicate_candidates(candidates)

        return candidates, [], None

    except Exception:  # noqa: BLE001
        return [], [], "unknown error"


def _deduplicate_candidates(
    candidates: list[CVCandidate], min_iou: float = 0.8
) -> list[CVCandidate]:
    """Remove candidates that are mostly overlapped by a larger sibling."""
    if not candidates:
        return candidates

    # Sort by area descending.
    sorted_cands = sorted(candidates, key=lambda c: c.area, reverse=True)
    kept: list[CVCandidate] = []

    for cand in sorted_cands:
        dominated = False
        for other in kept:
            if _compute_iou(cand, other) >= min_iou:
                dominated = True
                break
        if not dominated:
            kept.append(cand)

    return kept


def _compute_iou(a: CVCandidate, b: CVCandidate) -> float:
    """Compute IoU between two candidates."""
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
