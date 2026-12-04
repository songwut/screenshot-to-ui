from PIL import Image

from screenshot_to_ui.imaging.preview import draw_decomposition_preview


def test_draw_decomposition_preview(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "previews" / "decomposition.png"
    Image.new("RGB", (200, 150), "white").save(source)

    result = draw_decomposition_preview(
        source,
        [
            {
                "id": "card-001",
                "type": "card",
                "source_crop_bounds": [10, 10, 50, 40],
            },
            {
                "id": "icon-001",
                "type": "icon",
                "source_layout_bounds": [70, 20, 16, 16],
            },
        ],
        output,
    )

    assert result == output
    assert output.exists()
    with Image.open(output) as image:
        assert image.size == (200, 150)


def test_preview_skips_components_without_bounds(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "preview.png"
    Image.new("RGB", (40, 40), "white").save(source)

    draw_decomposition_preview(source, [{"id": "broken"}], output)
    assert output.exists()
