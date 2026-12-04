from screenshot_to_ui.core.manifest import Bounds


def test_bounds_from_list():
    bounds = Bounds.from_list([1, 2, 30, 40])
    assert (bounds.x, bounds.y, bounds.width, bounds.height) == (1, 2, 30, 40)
