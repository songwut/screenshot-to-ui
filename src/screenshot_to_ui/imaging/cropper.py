from pathlib import Path

from PIL import Image


def crop_component(
    source: Path,
    output: Path,
    bounds: tuple[int, int, int, int],
    padding: int = 8,
):
    with Image.open(source) as original:
        image = original.convert("RGBA")
    x, y, width, height = bounds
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
