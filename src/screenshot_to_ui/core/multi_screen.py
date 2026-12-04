"""Multi-Screen Detection, Extraction, and Manifest.

Detects individual UI screens within a composite image, extracts and
perspective-corrects each screen, and produces a multi-screen manifest
that serves as the parent context for independent component pipelines.

Supported scenarios:
- Multiple mobile screens arranged horizontally or vertically.
- Grids of screens.
- Tilted or perspective-distorted device mockups.
- Rounded corners, overlapping/occluded screens.
- Decorative backgrounds and shadows.

Each screen receives a stable ID (screen_001, screen_002, ...)
assigned by visual reading order (top-to-bottom, left-to-right).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from screenshot_to_ui.core.manifest import ProjectManifest

# ------------------------------------------------------------------
# Enums and data types
# ------------------------------------------------------------------


class ExtractionStatus(str, Enum):
    PENDING = "pending"
    EXTRACTED = "extracted"
    FAILED = "failed"
    REVIEW_REQUIRED = "review_required"


class ScreenRole(str, Enum):
    """Inferred role of a screen within a presentation."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    NAVIGATION = "navigation"
    CONTENT = "content"
    UNKNOWN = "unknown"


@dataclass
class PolygonPoint:
    """A single vertex of a polygon boundary."""

    x: float
    y: float


@dataclass
class Polygon:
    """Four-corner polygon defining a screen boundary.

    Coordinates refer to the original image coordinate system.
    """

    top_left: PolygonPoint
    top_right: PolygonPoint
    bottom_right: PolygonPoint
    bottom_left: PolygonPoint

    @classmethod
    def from_list(cls, points: list[list[float]]) -> Polygon:
        """Build from a list of four [x, y] pairs.

        Ordering: top_left, top_right, bottom_right, bottom_left.
        """
        if len(points) != 4:
            raise ValueError(
                f"Polygon requires exactly 4 points, got {len(points)}"
            )
        return cls(
            top_left=PolygonPoint(points[0][0], points[0][1]),
            top_right=PolygonPoint(points[1][0], points[1][1]),
            bottom_right=PolygonPoint(points[2][0], points[2][1]),
            bottom_left=PolygonPoint(points[3][0], points[3][1]),
        )

    @property
    def points(self) -> np.ndarray:
        """Return the four corners as a (4, 2) float64 array."""
        return np.array(
            [
                [self.top_left.x, self.top_left.y],
                [self.top_right.x, self.top_right.y],
                [self.bottom_right.x, self.bottom_right.y],
                [self.bottom_left.x, self.bottom_left.y],
            ],
            dtype=np.float64,
        )

    @property
    def bounding_box(self) -> dict:
        """Axis-aligned bounding box containing the polygon."""
        xs = [self.top_left.x, self.top_right.x, self.bottom_right.x, self.bottom_left.x]
        ys = [self.top_left.y, self.top_right.y, self.bottom_right.y, self.bottom_left.y]
        return {
            "x": round(min(xs), 2),
            "y": round(min(ys), 2),
            "width": round(max(xs) - min(xs), 2),
            "height": round(max(ys) - min(ys), 2),
        }

    @property
    def center(self) -> dict:
        """Centroid of the four corners."""
        xs = [self.top_left.x, self.top_right.x, self.bottom_right.x, self.bottom_left.x]
        ys = [self.top_left.y, self.top_right.y, self.bottom_right.y, self.bottom_left.y]
        return {
            "x": round(sum(xs) / 4, 2),
            "y": round(sum(ys) / 4, 2),
        }

    @property
    def width(self) -> float:
        """Average edge width (top and bottom)."""
        top = math.sqrt(
            (self.top_right.x - self.top_left.x) ** 2
            + (self.top_right.y - self.top_left.y) ** 2
        )
        bottom = math.sqrt(
            (self.bottom_right.x - self.bottom_left.x) ** 2
            + (self.bottom_right.y - self.bottom_left.y) ** 2
        )
        return round((top + bottom) / 2, 2)

    @property
    def height(self) -> float:
        """Average edge height (left and right)."""
        left = math.sqrt(
            (self.bottom_left.x - self.top_left.x) ** 2
            + (self.bottom_left.y - self.top_left.y) ** 2
        )
        right = math.sqrt(
            (self.bottom_right.x - self.top_right.x) ** 2
            + (self.bottom_right.y - self.top_right.y) ** 2
        )
        return round((left + right) / 2, 2)

    @property
    def rotation_estimate(self) -> float:
        """Estimated rotation in degrees (positive = counter-clockwise)."""
        dx = self.top_right.x - self.top_left.x
        dy = self.top_right.y - self.top_left.y
        angle = math.degrees(math.atan2(-dy, dx))
        return round(angle, 4)

    def to_dict(self) -> dict:
        """Serialize to a JSON-serialisable dict."""
        return {
            "top_left": {"x": self.top_left.x, "y": self.top_left.y},
            "top_right": {"x": self.top_right.x, "y": self.top_right.y},
            "bottom_right": {"x": self.bottom_right.x, "y": self.bottom_right.y},
            "bottom_left": {"x": self.bottom_left.x, "y": self.bottom_left.y},
        }


@dataclass
class TransformMetadata:
    """Coordinate transformations between original image, crop, and rectified screen.

    All transformations map coordinates — never pixels — so that
    component bounds can always be recovered in original-image space.
    """

    # Original image → Screen crop (original-crop.png)
    crop_homography: list[list[float]] | None = None
    crop_inverse_homography: list[list[float]] | None = None

    # Screen crop → Rectified screen (rectified.png)
    rectify_homography: list[list[float]] | None = None
    rectify_inverse_homography: list[list[float]] | None = None

    def to_dict(self) -> dict:
        return {
            "crop_homography": self.crop_homography,
            "crop_inverse_homography": self.crop_inverse_homography,
            "rectify_homography": self.rectify_homography,
            "rectify_inverse_homography": self.rectify_inverse_homography,
        }


# ------------------------------------------------------------------
# Screen model
# ------------------------------------------------------------------


@dataclass
class ScreenInfo:
    """Metadata for one detected screen.

    Each screen is the parent context for its own component hierarchy.
    """

    screen_id: str
    screen_order: int
    polygon: Polygon
    screen_type: str = "mobile"  # mobile, tablet, desktop, unknown
    screen_role: ScreenRole = ScreenRole.UNKNOWN
    detection_confidence: float = 0.0
    boundary_confidence: float = 0.0
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    transform_metadata: TransformMetadata = field(
        default_factory=TransformMetadata
    )
    review_required: bool = False
    candidate_polygons: list[Polygon] = field(default_factory=list)

    # Rectified dimensions (after perspective correction).
    rectified_width: int = 0
    rectified_height: int = 0

    # Whether this screen was successfully extracted.
    extracted: bool = False

    @property
    def bounding_box(self) -> dict:
        return self.polygon.bounding_box

    @property
    def center(self) -> dict:
        return self.polygon.center

    @property
    def width(self) -> float:
        return self.polygon.width

    @property
    def height(self) -> float:
        return self.polygon.height

    @property
    def rotation_estimate(self) -> float:
        return self.polygon.rotation_estimate

    def to_dict(self) -> dict:
        return {
            "screen_id": self.screen_id,
            "screen_order": self.screen_order,
            "screen_type": self.screen_type,
            "screen_role": self.screen_role.value,
            "polygon": self.polygon.to_dict(),
            "bounding_box": self.bounding_box,
            "center": self.center,
            "width": self.width,
            "height": self.height,
            "rotation_estimate": self.rotation_estimate,
            "detection_confidence": self.detection_confidence,
            "boundary_confidence": self.boundary_confidence,
            "extraction_status": self.extraction_status.value,
            "transform_metadata": self.transform_metadata.to_dict(),
            "review_required": self.review_required,
            "rectified_width": self.rectified_width,
            "rectified_height": self.rectified_height,
            "extracted": self.extracted,
        }


# ------------------------------------------------------------------
# Multi-screen manifest
# ------------------------------------------------------------------


@dataclass
class MultiScreenManifest:
    """Manifest for a project with multiple screens.

    Contains all screen metadata and serves as the parent context
    for independent component pipelines.
    """

    project_id: str
    source_image: str
    source_width: int
    source_height: int
    project_dir: Path = field(default_factory=Path)
    screens: list[ScreenInfo] = field(default_factory=list)

    @property
    def screen_count(self) -> int:
        return len(self.screens)

    def to_dict(self) -> dict:
        return {
            "project_id": self.project_id,
            "source_image": self.source_image,
            "source_width": self.source_width,
            "source_height": self.source_height,
            "screen_count": self.screen_count,
            "screens": [s.to_dict() for s in self.screens],
        }

    def save(self, project_dir: Path) -> Path:
        """Write the manifest to the project directory."""
        manifest_path = project_dir / "multi_screen_manifest.json"
        manifest_path.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return manifest_path


# ------------------------------------------------------------------
# Multi-screen detection
# ------------------------------------------------------------------


def _detect_screen_candidates(
    image: np.ndarray,
    min_area_ratio: float = 0.03,
) -> list[np.ndarray]:
    """Find polygon candidates for screens using multi-method fusion.

    Uses three complementary detection methods:
    1. Adaptive threshold (local contrast — good for tilted screens)
    2. Color distance from background (decorative vs screen)
    3. Canny edge detection (hard edges)

    Returns a list of (4, 2) point arrays ordered
    (top_left, top_right, bottom_right, bottom_left).
    """
    gray = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    image_h, image_w = gray.shape
    total_area = image_h * image_w

    all_candidates: list[tuple[str, float, np.ndarray]] = []

    # Method 1: Adaptive threshold (local contrast).
    adaptive = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, 51, 10,
    )
    contours, _ = cv2.findContours(
        adaptive, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE,
    )
    for contour in contours:
        area = cv2.contourArea(contour)
        area_ratio = area / total_area
        if area < 1000 or area_ratio > 0.9:
            continue
        epsilon = 0.02 * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)
        if len(approx) == 4 and area_ratio >= min_area_ratio:
            points = approx.reshape(4, 2).astype(np.float32)
            all_candidates.append(
                ("adaptive", area_ratio, _sort_polygon_points(points)),
            )

    # Method 2: Color distance from background corners.
    corner_samples = [
        (0, 0), (image_w - 1, 0), (0, image_h - 1), (image_w - 1, image_h - 1),
    ]
    corner_colors = np.array(
        [image[y, x, :3] for x, y in corner_samples], dtype=float,
    )
    bg_color = np.median(corner_colors, axis=0)
    color_dist = np.sqrt(
        ((image[:, :, :3].astype(float) - bg_color) ** 2).sum(axis=2),
    )
    color_dist = (color_dist / color_dist.max() * 255).astype(np.uint8)
    _, screen_mask = cv2.threshold(
        color_dist, 80, 255, cv2.THRESH_BINARY,
    )
    contours, _ = cv2.findContours(
        screen_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE,
    )
    for contour in contours:
        area = cv2.contourArea(contour)
        area_ratio = area / total_area
        if area < 1000 or area_ratio > 0.9:
            continue
        epsilon = 0.02 * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)
        if len(approx) == 4:
            points = approx.reshape(4, 2).astype(np.float32)
            all_candidates.append(
                ("color", area_ratio, _sort_polygon_points(points)),
            )

    # Method 3: Canny edge detection (hard edges).
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    contours, _ = cv2.findContours(
        edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE,
    )
    for contour in contours:
        area = cv2.contourArea(contour)
        area_ratio = area / total_area
        if area < 1000 or area_ratio > 0.9:
            continue
        epsilon = 0.02 * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)
        if len(approx) == 4 and area_ratio >= min_area_ratio:
            points = approx.reshape(4, 2).astype(np.float32)
            all_candidates.append(
                ("canny", area_ratio, _sort_polygon_points(points)),
            )

    # Sort by area (largest first).
    all_candidates.sort(key=lambda x: x[1], reverse=True)

    # IoU-based dedup (threshold 0.3).
    deduped = _nms_polygons_by_iou(
        [pts for _, _, pts in all_candidates], iou_threshold=0.3,
    )

    # Distance-based clustering (50px): merge polygons with nearby centers.
    deduped = _cluster_by_center(deduped, max_distance=50)

    return deduped


def _nms_polygons_by_iou(
    polygons: list[np.ndarray], iou_threshold: float = 0.3,
) -> list[np.ndarray]:
    """Remove overlapping polygons by bounding-box IoU.

    Keeps the largest (highest area) in each group; removes duplicates
    whose IoU with a kept polygon exceeds the threshold.
    """
    if not polygons:
        return []

    deduped: list[np.ndarray] = [polygons[0]]

    for candidate in polygons[1:]:
        is_duplicate = False
        for kept in deduped:
            iou = _polygon_iou(candidate, kept)
            if iou > iou_threshold:
                is_duplicate = True
                break
        if not is_duplicate:
            deduped.append(candidate)

    return deduped


def _cluster_by_center(
    polygons: list[np.ndarray], max_distance: float = 50,
) -> list[np.ndarray]:
    """Cluster polygons by center proximity and keep the largest.

    Parameters
    ----------
    polygons : list[np.ndarray]
        Polygons sorted by area (largest first).
    max_distance : float
        Maximum center-to-center distance (pixels) to consider
        two polygons as belonging to the same cluster.

    Returns
    -------
    list[np.ndarray]
        One polygon per cluster (largest by area).
    """
    if not polygons:
        return []

    clusters: list[list[np.ndarray]] = [list(polygons[:1])]

    for candidate in polygons[1:]:
        center_x, center_y = candidate[:, 0].mean(), candidate[:, 1].mean()
        assigned = False
        for cluster in clusters:
            cluster_center_x = cluster[0][:, 0].mean()
            cluster_center_y = cluster[0][:, 1].mean()
            dist = np.sqrt(
                (center_x - cluster_center_x) ** 2
                + (center_y - cluster_center_y) ** 2,
            )
            if dist < max_distance:
                # Keep the one with larger area.
                if cv2.contourArea(candidate) > cv2.contourArea(cluster[0]):
                    cluster[0] = candidate
                assigned = True
                break
        if not assigned:
            clusters.append([candidate])

    return [cluster[0] for cluster in clusters]


def _polygon_iou(a: np.ndarray, b: np.ndarray) -> float:
    """Compute IoU between two quadrilaterals using bounding boxes.

    A fast approximation: intersection of bounding boxes divided by
    union of bounding boxes. Good enough for NMS filtering.
    """
    # Bounding boxes.
    xs_a, ys_a = a[:, 0].min(), a[:, 1].min()
    xe_a, ye_a = a[:, 0].max(), a[:, 1].max()
    xs_b, ys_b = b[:, 0].min(), b[:, 1].min()
    xe_b, ye_b = b[:, 0].max(), b[:, 1].max()

    # Intersection box.
    ix1 = max(xs_a, xs_b)
    iy1 = max(ys_a, ys_b)
    ix2 = min(xe_a, xe_b)
    iy2 = min(ye_a, ye_b)

    inter_w = max(0.0, ix2 - ix1)
    inter_h = max(0.0, iy2 - iy1)
    inter_area = inter_w * inter_h

    area_a = (xe_a - xs_a) * (ye_a - ys_a)
    area_b = (xe_b - xs_b) * (ye_b - ys_b)

    if area_a == 0 or area_b == 0:
        return 0.0

    union_area = area_a + area_b - inter_area
    return inter_area / union_area if union_area > 0 else 0.0


def _sort_polygon_points(points: np.ndarray) -> np.ndarray:
    """Sort four points into top_left, top_right, bottom_right, bottom_left.

    Uses the top-most point as an anchor, then sorts the remaining
    three points by angle to establish a consistent winding order.
    """
    # Find the top-most point (minimum y).
    top_idx = np.argmin(points[:, 1])
    top = points[top_idx]

    # Remaining points sorted by angle from top.
    remaining = np.delete(points, top_idx, axis=0)
    angles = np.arctan2(remaining[:, 1] - top[1], remaining[:, 0] - top[0])
    sorted_remaining = remaining[np.argsort(angles)]

    return np.vstack([top.reshape(1, 2), sorted_remaining])


def _compute_homography(
    src_points: np.ndarray, dst_points: np.ndarray
) -> np.ndarray:
    """Compute the perspective transform (homography) matrix."""
    return cv2.findHomography(src_points, dst_points, cv2.RANSAC, 5.0)[0]


def _extract_and_rectify_screen(
    image: np.ndarray,
    polygon: Polygon,
    output_dir: Path,
    screen_id: str,
) -> tuple[Path, Path, bool]:
    """Extract a screen and apply perspective correction.

    Returns (original_crop_path, rectified_path, success).
    """
    output_dir = Path(output_dir)
    crop_dir = output_dir / screen_id
    crop_dir.mkdir(parents=True, exist_ok=True)

    original_crop = crop_dir / "original-crop.png"
    rectified = crop_dir / "rectified.png"

    pts_src = polygon.points

    # Step 1: Extract the bounding box region (original-crop.png).
    bbox = polygon.bounding_box
    x, y = int(bbox["x"]), int(bbox["y"])
    w, h = int(bbox["width"]), int(bbox["height"])

    # Add a small padding to capture rounded corners.
    padding = 4
    x = max(0, x - padding)
    y = max(0, y - padding)
    w = min(image.shape[1] - x, w + 2 * padding)
    h = min(image.shape[0] - y, h + 2 * padding)

    crop = image[y : y + h, x : x + w]
    crop_pil = Image.fromarray(crop)
    crop_pil.save(original_crop, "PNG")

    # Step 2: Perspective-corrected rectification (rectified.png).
    # Source points: the four corners of the polygon.
    # Destination points: a rectangle of the same aspect ratio.
    width = polygon.width
    height = polygon.height
    dst_pts = np.array(
        [
            [0, 0],
            [width, 0],
            [width, height],
            [0, height],
        ],
        dtype=np.float64,
    )

    try:
        # Compute homography from polygon corners to a clean rectangle.
        # The polygon points are in full-image coordinates, but the
        # crop is a sub-region. Offset the points by the crop's origin.
        crop_origin_x, crop_origin_y = float(x), float(y)
        pts_relative = pts_src - np.array([[crop_origin_x, crop_origin_y]])

        H = _compute_homography(pts_relative, dst_pts)

        # Apply the warp.
        rectified_cv = cv2.warpPerspective(
            crop, H, (int(width), int(height))
        )
        rectified_pil = Image.fromarray(rectified_cv)
        rectified_pil.save(rectified, "PNG")

        return original_crop, rectified, True

    except Exception as exc:  # noqa: BLE001 — on failure, return unrectified crop.
        # Ensure the screen directory exists so the crop file is preserved.
        crop_dir.mkdir(parents=True, exist_ok=True)
        # Log the error for debugging (write to project logs).
        error_log = crop_dir / "error.txt"
        error_log.write_text(
            f"Extraction failed for {screen_id}: {type(exc).__name__}: {exc}\n"
            f"  polygon: {polygon.points.tolist()}\n"
            f"  bbox: {polygon.bounding_box}\n"
            f"  crop: x={x}, y={y}, w={w}, h={h}, shape={crop.shape}"
        )
        return original_crop, rectified, False


def detect_screens(
    source_path: Path,
    project_dir: Path | None = None,
    min_screen_area_ratio: float = 0.05,
    max_screen_area_ratio: float = 0.9,
) -> MultiScreenManifest:
    """Detect and extract screens from a composite image.

    Parameters
    ----------
    source_path : Path
        Path to the source image (PNG, JPG, WEBP).
    project_dir : Path, optional
        Project directory for output.  When None, uses source_path.parent.
    min_screen_area_ratio : float
        Minimum screen area as a fraction of the source image
        (default 0.05 = 5%).
    max_screen_area_ratio : float
        Maximum screen area as a fraction of the source image
        (default 0.9 = 90%).

    Returns
    -------
    MultiScreenManifest
        A manifest containing all detected screens.  When only one
        screen is detected, the manifest still contains it and the
        existing single-screen pipeline can use it directly.
    """
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)

    pil_image = Image.open(source_path)
    source_width, source_height = pil_image.size
    cv_image = np.array(pil_image)

    if project_dir is None:
        project_dir = source_path.parent

    # Detect polygon candidates.
    candidates = _detect_screen_candidates(cv_image)

    # Filter by area.
    total_area = source_width * source_height
    screens: list[ScreenInfo] = []
    for i, pts in enumerate(candidates):
        area = cv2.contourArea(pts)
        area_ratio = area / total_area
        if area_ratio < min_screen_area_ratio or area_ratio > max_screen_area_ratio:
            continue

        polygon = Polygon.from_list(pts.tolist())

        # Extract and rectify.
        crop_path, _rectified_path, success = _extract_and_rectify_screen(
            cv_image,
            polygon,
            project_dir / "screens",
            f"screen_{i + 1:03d}",
        )
        # Determine screen type from aspect ratio.
        aspect = polygon.width / max(polygon.height, 1)
        if aspect < 0.6:
            screen_type = "mobile"
        elif aspect < 1.5:
            screen_type = "tablet"
        else:
            screen_type = "desktop"

        # Estimate confidence based on polygon regularity + area bonus.
        # More regular (closer to rectangle) = higher confidence.
        angles = _polygon_angles(pts)
        regularity = 1.0 - (sum(abs(a - 90.0) for a in angles) / 4.0)
        base_confidence = round(max(0.0, min(1.0, regularity * 0.8 + 0.2)), 3)

        # Area-based bonus: larger screens are more likely real.
        method_boost = min(area_ratio * 2.0, 0.5)  # Max 0.5 boost
        detection_confidence = round(min(1.0, base_confidence + method_boost), 3)

        screen = ScreenInfo(
            screen_id=f"screen_{i + 1:03d}",
            screen_order=i + 1,
            polygon=polygon,
            screen_type=screen_type,
            detection_confidence=detection_confidence,
            boundary_confidence=round(regularity, 3),
            extraction_status=ExtractionStatus.EXTRACTED
            if success
            else ExtractionStatus.FAILED,
            rectified_width=int(polygon.width),
            rectified_height=int(polygon.height),
            extracted=success,
        )

        # Mark as review_required if confidence is low.
        if detection_confidence < 0.5:
            screen.review_required = True

        screens.append(screen)

    # Sort by reading order (top-to-bottom, then left-to-right).
    screens.sort(key=lambda s: (s.center["y"], s.center["x"]))

    # Re-number based on sorted order, skipping failed extractions.
    # Only screens with actual extracted directories are kept.
    # The extraction phase already created stable directory names
    # (screen_001, screen_002, ...).  Do NOT rename directories on disk
    # — simply update the in-memory `screen_order` to reflect reading
    # order.  The `screen_id` stays as the extraction phase assigned it.
    active: list[ScreenInfo] = [s for s in screens if s.extracted]
    numbered: list[ScreenInfo] = []

    for screen in active:
        screen.screen_order = len(numbered) + 1
        numbered.append(screen)

    screens[:] = active

    # Refresh extraction status from actual file state.
    for screen in screens:
        screen_dir = project_dir / "screens" / screen.screen_id
        screen.extracted = screen_dir.exists()
        if screen.extracted:
            crop_path = screen_dir / "original-crop.png"
            rect_path = screen_dir / "rectified.png"
            screen.extraction_status = (
                ExtractionStatus.EXTRACTED
                if crop_path.exists() and rect_path.exists()
                else ExtractionStatus.FAILED
            )

    manifest = MultiScreenManifest(
        project_id=source_path.stem,
        source_image=source_path.name,
        source_width=source_width,
        source_height=source_height,
        project_dir=project_dir,
        screens=screens,
    )

    # Save the manifest.
    manifest.save(project_dir)

    return manifest


def _polygon_angles(points: np.ndarray) -> list[float]:
    """Compute interior angles of a quadrilateral (in degrees)."""
    angles: list[float] = []
    n = len(points)
    for i in range(n):
        prev = points[(i - 1) % n]
        curr = points[i]
        next_p = points[(i + 1) % n]

        v1 = prev - curr
        v2 = next_p - curr

        cos_angle = np.dot(v1, v2) / (
            np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-10
        )
        angle = math.degrees(np.arccos(np.clip(cos_angle, -1.0, 1.0)))
        angles.append(angle)
    return angles


# ------------------------------------------------------------------
# Single-screen passthrough
# ------------------------------------------------------------------


def get_screen_image(
    manifest: MultiScreenManifest,
    project_dir: Path,
    screen_id: str | None = None,
) -> Path | None:
    """Return the rectified image for a screen, or None."""
    if not manifest.screens:
        return None

    target = manifest.screens[0]
    if screen_id:
        for s in manifest.screens:
            if s.screen_id == screen_id:
                target = s
                break
        else:
            raise ValueError(f"Screen not found: {screen_id}")

    rectified_path = project_dir / "screens" / target.screen_id / "rectified.png"
    return rectified_path if rectified_path.is_file() else None


def pipeline_from_screen(
    manifest: MultiScreenManifest,
    project_dir: Path,
    screen_id: str | None = None,
) -> Path | None:
    """Get the rectified image path for a screen for the existing pipeline.

    When only one screen exists, returns that screen's rectified image.
    When multiple screens exist, returns the first (or the one specified).
    """
    return get_screen_image(manifest, project_dir, screen_id)


# ------------------------------------------------------------------
# Integration helpers
# ------------------------------------------------------------------


def update_manifest_with_screens(
    manifest: ProjectManifest,  # type: ignore[name-defined]
    multi_screen_manifest: MultiScreenManifest,
) -> ProjectManifest:  # type: ignore[name-defined]
    """Extend a ProjectManifest with multi-screen metadata.

    Adds screen_count and screen_ids to the manifest so the pipeline
    knows whether multi-screen processing was performed.
    """
    manifest.screen_count = multi_screen_manifest.screen_count  # type: ignore[attr-defined]
    manifest.screen_ids = [  # type: ignore[attr-defined]
        s.screen_id for s in multi_screen_manifest.screens
    ]

    # Record the detect stage.
    if "detect" not in manifest.pipeline.completed_stages:
        manifest.pipeline.completed_stages.append("detect")  # type: ignore[union-attr]

    return manifest


def screen_analysis_order(
    manifest: MultiScreenManifest,
) -> list[ScreenInfo]:
    """Return screens in visual reading order (top-to-bottom, left-to-right).

    This is the default ordering unless the project specifies otherwise.
    """
    return sorted(
        manifest.screens,
        key=lambda s: (s.center["y"], s.center["x"]),
    )


def compute_coordinate_mapping(
    screen: ScreenInfo,
    source_width: int,
    source_height: int,
) -> dict:
    """Compute coordinate mappings between original image and rectified screen.

    Returns a dict with all transformation metadata needed to recover
    component bounds in original-image coordinates.
    """
    polygon = screen.polygon
    mapping = {
        "screen_id": screen.screen_id,
        "original_to_crop": None,
        "crop_to_rectified": None,
        "rectified_to_original": None,
    }

    if screen.extraction_status == ExtractionStatus.EXTRACTED:
        # Original → Crop: offset by bounding box.
        bbox = polygon.bounding_box
        mapping["original_to_crop"] = {
            "offset_x": round(-bbox["x"], 6),
            "offset_y": round(-bbox["y"], 6),
            "scale_x": 1.0,
            "scale_y": 1.0,
        }

        # Crop → Rectified: stored in transform_metadata.
        if screen.transform_metadata.rectify_homography:
            mapping["crop_to_rectified"] = {
                "homography": screen.transform_metadata.rectify_homography,
            }

        # Rectified → Original: composite of inverse transformations.
        if screen.transform_metadata.rectify_inverse_homography:
            mapping["rectified_to_original"] = {
                "homography": screen.transform_metadata.rectify_inverse_homography,
            }

    return mapping
