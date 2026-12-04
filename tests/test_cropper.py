from PIL import Image

from screenshot_to_ui.imaging.cropper import crop_component


def test_crop_component_clamps_to_image(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "crop.png"
    Image.new("RGB", (100, 100), "white").save(source)
    result = crop_component(source, output, (0, 0, 20, 20), padding=8)
    assert output.exists()
    assert result["crop_width"] == 28
    assert result["crop_height"] == 28
