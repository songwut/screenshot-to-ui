from pathlib import Path

from PIL import Image


def crop_component(
    source: Path,
    output: Path,
    bounds: tuple[int, int, int, int],
    padding: int = 8,
    visual_bounds: tuple[float, float, float, float] | None = None,
):
    with Image.open(source) as original:
        image = original.convert("RGBA")
    x, y, width, height = bounds
    # When the rendered visual bounds (e.g. a drawn shadow or glow) extend
    # beyond the layout box, grow the crop to the visual size but keep the
    # layout box centered, so the object sits in the middle of the crop.
    if visual_bounds is not None:
        _, _, vw, vh = visual_bounds
        if vw > width or vh > height:
            width = max(width, round(vw))
            height = max(height, round(vh))
            x = round(x + (bounds[2] - width) / 2)
            y = round(y + (bounds[3] - height) / 2)
    left = max(0, x - padding)
    top = max(0, y - padding)
    right = min(image.width, x + width + padding)
    bottom = min(image.height, y + height + padding)
    crop = image.crop((left, top, right, bottom))
    output.parent.mkdir(parents=True, exist_ok=True)
    crop.save(output)
    return {
        "crop_width": crop.width,
        "crop_height": crop.height,
        "source_origin": [left, top],
        "component_origin_in_crop": [x - left, y - top],
        "component_size": [width, height],
    }
