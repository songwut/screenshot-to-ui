"""Image preprocessing for Vision LLM analysis.

Generates a standardized 1024×1024 square image with white background,
preserves the original aspect ratio, centers the image, and applies
mild CLAHE contrast enhancement to improve visual distinction between
nearby pixel colours.

The original image is never modified — it remains the source of truth
for all geometry operations.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

CANVAS_SIZE = 1024
DEFAULT_CLAHE_CLIP_LIMIT = 1.5
DEFAULT_CLAHE_GRID_SIZE = 8
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


# ------------------------------------------------------------------
# Coordinate transform helpers
# ------------------------------------------------------------------

def compute_transform(
    original_width: int,
    original_height: int,
    canvas_size: int = CANVAS_SIZE,
    _scale: float | None = None,
) -> dict:
    """Calculate the exact transformation between original and canvas coordinates.

    Model::

        x_processed = x_original * scale + offset_x
        y_processed = y_original * scale + offset_y

    Inverse::

        x_original = (x_processed - offset_x) / scale
        y_original = (y_processed - offset_y) / scale

    Returns a dict with all transform parameters (float values — no
    rounding until raster operations).

    Parameters
    ----------
    _scale : float, optional
        Pre-computed scale factor.  When given, this value is used
        directly instead of being recalculated from the dimensions.
        This allows callers to apply custom scaling (e.g. capping at 1.0)
        while keeping the transform metadata consistent.
    """
    scale = _scale if _scale is not None else min(
        canvas_size / original_width, canvas_size / original_height
    )
    scaled_w = original_width * scale
    scaled_h = original_height * scale
    offset_x = (canvas_size - scaled_w) / 2
    offset_y = (canvas_size - scaled_h) / 2

    return {
        "original_width": original_width,
        "original_height": original_height,
        "output_width": canvas_size,
        "output_height": canvas_size,
        "scaled_width": round(scaled_w, 6),
        "scaled_height": round(scaled_h, 6),
        "scale": round(scale, 10),
        "offset_x": round(offset_x, 6),
        "offset_y": round(offset_y, 6),
        "padding_left": round(offset_x, 6),
        "padding_top": round(offset_y, 6),
        "padding_right": round(canvas_size - scaled_w - offset_x, 6),
        "padding_bottom": round(canvas_size - scaled_h - offset_y, 6),
    }


def original_to_processed(
    x: float, y: float, transform: dict
) -> tuple[float, float]:
    """Convert original-image coordinates to canvas coordinates."""
    return (
        x * transform["scale"] + transform["offset_x"],
        y * transform["scale"] + transform["offset_y"],
    )


def processed_to_original(
    x: float, y: float, transform: dict
) -> tuple[float, float]:
    """Convert canvas coordinates back to original-image coordinates."""
    return (
        (x - transform["offset_x"]) / transform["scale"],
        (y - transform["offset_y"]) / transform["scale"],
    )


def original_bbox_to_processed(
    bbox: list[float], transform: dict
) -> list[float]:
    """Convert ``[x, y, width, height]`` from original to canvas space."""
    ox, oy = bbox[0], bbox[1]
    wx, wy = (
        ox + bbox[2],
        oy + bbox[3],
    )
    px, py = original_to_processed(ox, oy, transform)
    pw, ph = original_to_processed(wx, wy, transform)
    return [round(px, 6), round(py, 6), round(pw - px, 6), round(ph - py, 6)]


def processed_bbox_to_original(
    bbox: list[float], transform: dict
) -> list[float]:
    """Convert ``[x, y, width, height]`` from canvas to original space."""
    ox, oy = bbox[0], bbox[1]
    wx, wy = (
        ox + bbox[2],
        oy + bbox[3],
    )
    px, py = processed_to_original(ox, oy, transform)
    pw, ph = processed_to_original(wx, wy, transform)
    return [round(px, 6), round(py, 6), round(pw - px, 6), round(ph - py, 6)]


# ------------------------------------------------------------------
# Image loader / validator
# ------------------------------------------------------------------

def _load_pil(path: Path) -> Image.Image:
    """Open and validate a supported image file."""
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported format: {path.suffix}. "
            f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    image = Image.open(path)
    image.load()  # force full read — catch truncated files early
    return image


# ------------------------------------------------------------------
# Core preprocessor
# ------------------------------------------------------------------

def preprocess_image(
    source_path: Path,
    output_path: Path | None = None,
    output_dir: Path | None = None,
    canvas_size: int = CANVAS_SIZE,
    contrast: float = 1.0,
    clahe_clip_limit: float = DEFAULT_CLAHE_CLIP_LIMIT,
    clahe_grid_size: tuple[int, int] = (DEFAULT_CLAHE_GRID_SIZE, DEFAULT_CLAHE_GRID_SIZE),
    no_enhancement: bool = False,
    no_upscale: bool = False,
    enhancement_settings: dict | None = None,
    interpolation: str = "lanczos",
) -> dict:
    """Preprocess a screenshot for Vision LLM analysis.

    Generates a ``*_llm.png`` (``canvas_size × canvas_size``) with a white
    background, centres the scaled image, and applies mild CLAHE enhancement
    to the luminance channel only.

    The original file is **never** modified.

    Parameters
    ----------
    source_path : Path
        Path to the source image (PNG, JPG, JPEG, WEBP).
    output_path : Path, optional
        Direct path for the output image.  When ``None`` and
        ``output_dir`` is given, the image is saved as
        ``{stem}_llm.png`` inside ``output_dir``.
    output_dir : Path, optional
        Directory to save the processed image.  Ignored when
        ``output_path`` is given.
    canvas_size : int
        Fixed output canvas size (default 1024).
    contrast : float
        Contrast multiplier (1.0 = no change, >1.0 = increase).
    clahe_clip_limit : float
        CLAHE clip limit for adaptive histogram equalisation.
    clahe_grid_size : tuple[int, int]
        CLAHE grid size (cells per axis).
    no_enhancement : bool
        Skip CLAHE + contrast enhancement entirely.
    no_upscale : bool
        Do not upscale images smaller than the canvas.
    enhancement_settings : dict, optional
        Arbitrary enhancement settings to embed in metadata.
    interpolation : str
        PIL interpolation method (default ``"lanczos"``).

    Returns
    -------
    dict
        The full transformation metadata, also written to
        ``*_transform.json`` alongside the image.
    """
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)

    pil_image = _load_pil(source_path)
    original_width, original_height = pil_image.size

    # Determine the scaling factor.  ``no_upscale`` caps scale at 1.0.
    scale = min(
        canvas_size / original_width,
        canvas_size / original_height,
    )
    if no_upscale and scale > 1.0:
        scale = 1.0

    scaled_w = round(original_width * scale)
    scaled_h = round(original_height * scale)

    # Map PIL interpolation names to cv2 flags.
    interp_map = {
        "lanczos": cv2.INTER_LANCZOS4,
        "bicubic": cv2.INTER_CUBIC,
        "bilinear": cv2.INTER_LINEAR,
        "nearest": cv2.INTER_NEAREST,
        "area": cv2.INTER_AREA,
    }
    cv2_interpolator = interp_map.get(interpolation, cv2.INTER_LANCZOS4)

    # Scale the image.
    cv_image = cv2.cvtColor(
        np.array(pil_image), cv2.COLOR_RGBA2BGRA
        if pil_image.mode == "RGBA" else cv2.COLOR_RGB2BGR
    )
    resized = cv2.resize(cv_image, (scaled_w, scaled_h), interpolation=cv2_interpolator)

    # Enhance (luminance-only CLAHE) if not disabled.
    if not no_enhancement:
        lab = cv2.cvtColor(resized, cv2.COLOR_BGR2LAB)
        l_channel = lab[:, :, 0].astype(np.float32) / 255.0

        # Apply CLAHE on the luminance channel.
        clahe = cv2.createCLAHE(
            clipLimit=clahe_clip_limit,
            tileGridSize=clahe_grid_size,
        )
        l_enhanced = clahe.apply((l_channel * 255).astype(np.uint8)).astype(np.float32) / 255.0

        # Apply additional contrast boost on luminance.
        if contrast != 1.0:
            l_enhanced = np.clip(l_enhanced * contrast, 0.0, 1.0)

        lab[:, :, 0] = (l_enhanced * 255).astype(np.uint8)
        enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

        # If the original had an alpha channel, composite onto white canvas.
        if pil_image.mode == "RGBA":
            alpha = pil_image.split()[3]
            np.array(alpha)
        else:
            pass

    # Create white canvas and place the (enhanced) image centred.
    canvas = np.full((canvas_size, canvas_size, 3), 255, dtype=np.uint8)  # white BGR

    transform = compute_transform(
        original_width, original_height, canvas_size, _scale=scale
    )
    x_off = round(transform["offset_x"])
    y_off = round(transform["offset_y"])

    canvas[y_off : y_off + scaled_h, x_off : x_off + scaled_w] = (
        enhanced if not no_enhancement else resized
    )

    # Composite alpha onto white background if the source was RGBA.
    if pil_image.mode == "RGBA" and not no_enhancement:
        alpha_raw = pil_image.split()[3]
        # Resize the alpha channel to the canvas size (it's still at
        # the original image dimensions).
        alpha_resized = alpha_raw.resize(
            (canvas_size, canvas_size), Image.LANCZOS
        )
        alpha_float = (
            np.array(alpha_resized, dtype=np.float32) / 255.0
        )
        white_bg = np.full((canvas_size, canvas_size, 3), 255, dtype=np.uint8)
        # Per-pixel alpha compositing: canvas * alpha + white_bg * (1 - alpha)
        canvas = (canvas.astype(np.float32) * alpha_float[:, :, np.newaxis]
                  + white_bg.astype(np.float32) * (1 - alpha_float[:, :, np.newaxis]))
        canvas = canvas.clip(0, 255).astype(np.uint8)

    # Convert to RGB for saving.
    result_rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    result_pil = Image.fromarray(result_rgb, "RGB")

    # Build enhancement metadata.
    if enhancement_settings is None:
        enhancement_settings = {}
    enhancement_settings.update(
        {
            "clahe_clip_limit": clahe_clip_limit,
            "clahe_grid_size": list(clahe_grid_size),
            "contrast": contrast,
            "applied": not no_enhancement,
        }
    )

    transform["enhancement_settings"] = enhancement_settings
    transform["interpolation_method"] = interpolation

    # Save outputs.
    if output_path is None and output_dir is not None:
        output_path = Path(output_dir) / f"{source_path.stem}_llm.png"
    if output_path is not None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result_pil.save(output_path, "PNG")

    transform_path = output_path.with_suffix(".transform.json") if output_path else None
    if transform_path is not None:
        transform_path = Path(transform_path)
        transform_path.parent.mkdir(parents=True, exist_ok=True)
        transform_path.write_text(
            json.dumps(transform, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return {
        "source_path": str(source_path),
        "output_path": str(output_path) if output_path else None,
        "transform_path": str(transform_path) if transform_path else None,
        "transform": transform,
    }


# ------------------------------------------------------------------
# Convenience helpers for pipeline integration
# ------------------------------------------------------------------

_preprocessed_cache: dict[str, dict] = {}


def get_preprocessed_image(
    source_path: Path,
    project_dir: Path | None = None,
    **kwargs,
) -> Path | None:
    """Return the preprocessed image path, or the source if preprocessing is skipped.

    Caches results by source path to avoid re-processing unchanged files.
    When ``project_dir`` is given, saves the preprocessed image to
    ``project_dir/source/preprocessed.png`` (the 1024×1024 1:1 square canvas).
    """
    resolved = str(Path(source_path).resolve())
    cache_key = f"{resolved}:{json.dumps(kwargs, sort_keys=True)}"

    if cache_key in _preprocessed_cache:
        cached = _preprocessed_cache[cache_key]
        cached_path = Path(cached["output_path"])
        if cached_path.exists() and Path(source_path).stat().st_mtime <= cached_path.stat().st_mtime:
            return cached_path

    if project_dir is not None:
        source_path = Path(source_path)
        kwargs["output_path"] = (
            project_dir / "source" / "preprocessed.png"
        )

    result = preprocess_image(source_path, **kwargs)
    _preprocessed_cache[cache_key] = result

    # Also save transform metadata to /analysis/ for downstream use.
    output_path = result.get("output_path")
    transform_path = result.get("transform_path")
    if output_path and transform_path:
        analysis_dir = Path(project_dir) / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        analysis_transform = analysis_dir / "preprocessed.transform.json"
        shutil.copy2(transform_path, analysis_transform)

    return Path(result["output_path"]) if result.get("output_path") else None


def get_transform(source_path: Path) -> dict | None:
    """Load the transformation metadata for a source image."""
    resolved = Path(source_path).resolve()
    project_dir = None
    # Try common project layouts
    for candidate in [
        resolved.parent.parent / "source",  # projects/{name}/source/
        resolved.parent,  # projects/{name}/
    ]:
        if candidate.is_dir():
            project_dir = candidate
            break

    if project_dir is None:
        return None

    stem = resolved.stem
    transform_path = project_dir / f"{stem}_llm.transform.json"
    if transform_path.is_file():
        return json.loads(transform_path.read_text(encoding="utf-8"))

    # Fallback: look for transform in the same directory as the source
    fallback = resolved.with_suffix(".transform.json")
    if fallback.is_file():
        return json.loads(fallback.read_text(encoding="utf-8"))

    return None
