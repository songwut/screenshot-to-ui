"""Tests for the Image Preprocessing Utility.

Covers: landscape, portrait, square, extreme aspect ratios, transparent PNG,
small images with upscaling disabled, coordinate round-trip, bounding-box
transform, output dimensions and centering, contrast disabled mode,
original file integrity.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from PIL import Image

from screenshot_to_ui.imaging.preprocessing import (
    CANVAS_SIZE,
    compute_transform,
    original_bbox_to_processed,
    original_to_processed,
    preprocess_image,
    processed_bbox_to_original,
    processed_to_original,
)

# ------------------------------------------------------------------
# Preprocessing — image types
# ------------------------------------------------------------------


def test_landscape_image(tmp_path: Path) -> None:
    """Landscape image scales to fit within 1024×1024, preserving aspect ratio."""
    source = tmp_path / "landscape.png"
    Image.new("RGB", (1920, 1080), "royalblue").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    out = Path(result["output_path"])
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (CANVAS_SIZE, CANVAS_SIZE)
    t = result["transform"]
    assert t["original_width"] == 1920
    assert t["original_height"] == 1080
    # Width fills the canvas; height is letterboxed.
    assert math.isclose(t["scaled_width"], CANVAS_SIZE, abs_tol=1)
    assert t["scaled_height"] < CANVAS_SIZE
    assert math.isclose(t["padding_top"], t["padding_bottom"], abs_tol=1)


def test_portrait_image(tmp_path: Path) -> None:
    """Portrait image scales to fit, preserving aspect ratio."""
    source = tmp_path / "portrait.png"
    Image.new("RGB", (1080, 1920), "forestgreen").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    out = Path(result["output_path"])
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (CANVAS_SIZE, CANVAS_SIZE)
    t = result["transform"]
    # 1080×1920 scaled to fit 1024: scaled_height = 1024 (fills canvas),
    # scaled_width = 1024 * 1080/1920 = 576 (letterboxed).
    assert math.isclose(t["scaled_height"], CANVAS_SIZE, abs_tol=1)
    assert t["scaled_width"] < CANVAS_SIZE
    assert math.isclose(t["padding_left"], t["padding_right"], abs_tol=1)


def test_square_image(tmp_path: Path) -> None:
    """A square image fills the canvas exactly (no letterboxing)."""
    source = tmp_path / "square.png"
    Image.new("RGB", (800, 800), "crimson").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    t = result["transform"]
    assert math.isclose(t["scaled_width"], CANVAS_SIZE, abs_tol=1)
    assert math.isclose(t["scaled_height"], CANVAS_SIZE, abs_tol=1)
    assert math.isclose(t["padding_left"], 0.0, abs_tol=1)
    assert math.isclose(t["padding_top"], 0.0, abs_tol=1)


def test_very_wide_image(tmp_path: Path) -> None:
    """Extreme landscape: width fills canvas, tall letterbox bands."""
    source = tmp_path / "ultrawide.png"
    Image.new("RGB", (3840, 540), "steelblue").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    t = result["transform"]
    assert math.isclose(t["scaled_width"], CANVAS_SIZE, abs_tol=1)
    assert t["scaled_height"] < CANVAS_SIZE
    assert math.isclose(t["padding_top"], t["padding_bottom"], abs_tol=1)
    assert t["padding_top"] > 0  # letterbox expected


def test_very_tall_image(tmp_path: Path) -> None:
    """Extreme portrait: height fills canvas, side padding."""
    source = tmp_path / "ultratall.png"
    Image.new("RGB", (540, 3840), "darkgreen").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    t = result["transform"]
    assert math.isclose(t["scaled_height"], CANVAS_SIZE, abs_tol=1)
    assert t["scaled_width"] < CANVAS_SIZE
    assert math.isclose(t["padding_left"], t["padding_right"], abs_tol=1)


def test_transparent_png(tmp_path: Path) -> None:
    """RGBA images are composited onto a white background."""
    source = tmp_path / "transparent.png"
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    # Draw a semi-transparent red square in the centre.
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    draw.rectangle((100, 100, 412, 412), fill=(255, 0, 0, 128))
    img.save(source)

    result = preprocess_image(source, output_dir=tmp_path)
    out = Path(result["output_path"])
    assert out.exists()
    with Image.open(out) as img:
        assert img.mode == "RGB"  # alpha composited away
        assert img.size == (CANVAS_SIZE, CANVAS_SIZE)


def test_small_image_no_upscale(tmp_path: Path) -> None:
    """Small images are not upscaled when --no-upscale is set."""
    source = tmp_path / "small.png"
    Image.new("RGB", (100, 100), "gold").save(source)

    result = preprocess_image(source, output_dir=tmp_path, no_upscale=True)
    t = result["transform"]
    # Scale is capped at 1.0, so scaled dimensions equal original.
    assert t["scale"] <= 1.0
    assert t["scaled_width"] == 100
    assert t["scaled_height"] == 100
    # Should still be centred.
    assert math.isclose(t["padding_left"], t["padding_right"], abs_tol=1)


# ------------------------------------------------------------------
# Coordinate transform — round-trip
# ------------------------------------------------------------------


def test_coordinate_round_trip() -> None:
    """Forward then inverse transform returns the original coordinates."""
    transform = compute_transform(1920, 1080)

    for ox, oy in [(0, 0), (960, 540), (1919, 1079), (100, 200), (1800, 900)]:
        px, py = original_to_processed(ox, oy, transform)
        ix, iy = processed_to_original(px, py, transform)
        assert math.isclose(ix, float(ox), abs_tol=0.01)
        assert math.isclose(iy, float(oy), abs_tol=0.01)


def test_bounding_box_transform() -> None:
    """Bounding-box transform preserves area within rounding tolerance."""
    transform = compute_transform(1920, 1080)
    bbox = [100.0, 200.0, 300.0, 400.0]

    processed = original_bbox_to_processed(bbox, transform)
    back = processed_bbox_to_original(processed, transform)

    # Area should be preserved within ~1% (scaling distorts slightly at edges).
    original_area = bbox[2] * bbox[3]
    back_area = back[2] * back[3]
    assert math.isclose(original_area, back_area, rel_tol=0.01)

    # Top-left corner should round-trip.
    assert math.isclose(back[0], bbox[0], abs_tol=1.0)
    assert math.isclose(back[1], bbox[1], abs_tol=1.0)


# ------------------------------------------------------------------
# Output validation
# ------------------------------------------------------------------


def test_output_dimensions(tmp_path: Path) -> None:
    """Output image is exactly 1024×1024 pixels."""
    source = tmp_path / "test.png"
    Image.new("RGB", (1280, 720), "navy").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    out = Path(result["output_path"])
    assert out.exists()
    with Image.open(out) as img:
        w, h = img.size
        assert w == CANVAS_SIZE
        assert h == CANVAS_SIZE


def test_image_centered(tmp_path: Path) -> None:
    """The scaled image is centred on the canvas (small rounding tolerance)."""
    source = tmp_path / "centered.png"
    Image.new("RGB", (1600, 900), "teal").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    out = Path(result["output_path"])
    with Image.open(out) as img:
        pixels = list(img.getdata())
        canvas_size = img.size[0]
        # Top row should be all white (padding).
        top_row = pixels[:canvas_size]
        for r in top_row:
            assert r == (255, 255, 255)
        # Bottom row should also be white.
        bottom_row = pixels[(canvas_size - 1) * canvas_size :]
        for r in bottom_row:
            assert r == (255, 255, 255)


def test_no_enhancement_mode(tmp_path: Path) -> None:
    """With --no-enhancement, no CLAHE is applied."""
    source = tmp_path / "enhance_test.png"
    Image.new("RGB", (800, 600), "orange").save(source)

    result = preprocess_image(
        source, output_dir=tmp_path, no_enhancement=True
    )
    t = result["transform"]
    assert t["enhancement_settings"]["applied"] is False
    assert t["enhancement_settings"]["contrast"] == 1.0


def test_original_file_untouched(tmp_path: Path) -> None:
    """The source file is never modified by preprocessing."""
    source = tmp_path / "untouched.png"
    # Create a real minimal PNG (1×1 red pixel).
    Image.new("RGB", (1, 1), "red").save(source)
    original_data = source.read_bytes()
    original_mtime = source.stat().st_mtime

    preprocess_image(source, output_dir=tmp_path)

    assert source.read_bytes() == original_data
    assert source.stat().st_mtime == original_mtime


# ------------------------------------------------------------------
# Transform metadata
# ------------------------------------------------------------------


def test_transform_metadata_saved(tmp_path: Path) -> None:
    """The transform JSON is saved alongside the processed image."""
    source = tmp_path / "meta_test.png"
    Image.new("RGB", (1024, 768), "purple").save(source)
    result = preprocess_image(source, output_dir=tmp_path)

    tpath = Path(result["transform_path"])
    assert tpath.exists()

    metadata = json.loads(tpath.read_text(encoding="utf-8"))
    required_keys = {
        "original_width",
        "original_height",
        "output_width",
        "output_height",
        "scaled_width",
        "scaled_height",
        "scale",
        "offset_x",
        "offset_y",
        "padding_left",
        "padding_top",
        "padding_right",
        "padding_bottom",
        "enhancement_settings",
        "interpolation_method",
    }
    assert required_keys.issubset(set(metadata.keys()))
    assert metadata["output_width"] == CANVAS_SIZE
    assert metadata["output_height"] == CANVAS_SIZE


# ------------------------------------------------------------------
# Edge cases
# ------------------------------------------------------------------


def test_single_pixel_image(tmp_path: Path) -> None:
    """A 1×1 image is centred with maximum padding when no_upscale."""
    source = tmp_path / "tiny.png"
    Image.new("RGB", (1, 1), "red").save(source)

    result = preprocess_image(source, output_dir=tmp_path, no_upscale=True)
    t = result["transform"]
    # With no_upscale, scale is capped at 1.0, so scaled = original.
    assert t["scale"] <= 1.0
    assert t["scaled_width"] == 1
    assert t["scaled_height"] == 1
    # Should be centred.
    assert math.isclose(
        t["padding_left"], t["padding_right"], abs_tol=1
    )


def test_jpeg_input(tmp_path: Path) -> None:
    """JPEG inputs are handled correctly (no alpha)."""
    source = tmp_path / "photo.jpg"
    Image.new("RGB", (1280, 720), "brown").save(source, "JPEG")

    result = preprocess_image(source, output_dir=tmp_path)
    out = Path(result["output_path"])
    assert out.exists()
    assert out.suffix == ".png"  # output is always PNG


def test_webp_input(tmp_path: Path) -> None:
    """WEBP inputs are handled correctly."""
    source = tmp_path / "photo.webp"
    Image.new("RGB", (1920, 1080), "cyan").save(source, "WEBP")

    result = preprocess_image(source, output_dir=tmp_path)
    out = Path(result["output_path"])
    assert out.exists()


def test_unsupported_format_raises(tmp_path: Path) -> None:
    """Unsupported formats raise ValueError."""
    source = tmp_path / "image.gif"
    source.write_bytes(b"GIF89a" + b"\x00" * 100)

    with pytest.raises(ValueError, match="Unsupported format"):
        preprocess_image(source, output_dir=tmp_path)


def test_nonexistent_file_raises(tmp_path: Path) -> None:
    """Missing source files raise FileNotFoundError."""
    source = tmp_path / "missing.png"

    with pytest.raises(FileNotFoundError):
        preprocess_image(source, output_dir=tmp_path)


# ------------------------------------------------------------------
# CLI command smoke test
# ------------------------------------------------------------------


def test_preprocess_cli_command(tmp_path: Path) -> None:
    """The ``preprocess`` CLI command produces output files."""
    source = tmp_path / "cli_test.png"
    Image.new("RGB", (1280, 720), "coral").save(source)

    runner = pytest.importorskip("typer.testing").CliRunner()
    # Import the CLI module to register the command.
    import screenshot_to_ui.cli

    result = runner.invoke(
        screenshot_to_ui.cli.app,
        ["preprocess", str(source)],
    )
    assert result.exit_code == 0, result.output
    assert "Preprocessed:" in result.output

    # Verify files were created.
    expected_image = tmp_path / "cli_test_llm.png"
    expected_transform = tmp_path / "cli_test_llm.transform.json"
    assert expected_image.exists()
    assert expected_transform.exists()


def test_transform_with_precomputed_scale() -> None:
    """compute_transform accepts a pre-computed scale for no_upscale."""
    # Normal case: 1920×1080 → scale = 1024/1920 ≈ 0.5333
    t1 = compute_transform(1920, 1080)
    assert math.isclose(t1["scale"], 1024 / 1920, abs_tol=1e-10)

    # With a pre-computed scale (e.g. capped at 1.0).
    t2 = compute_transform(100, 100, _scale=1.0)
    assert t2["scale"] == 1.0
    assert t2["scaled_width"] == 100
    assert t2["scaled_height"] == 100
