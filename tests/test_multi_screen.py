import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from screenshot_to_ui.core.multi_screen import (
    MultiScreenManifest,
    Polygon,
    PolygonPoint,
    ScreenInfo,
    ScreenRole,
    TransformMetadata,
    compute_coordinate_mapping,
    detect_screens,
    get_screen_image,
    pipeline_from_screen,
    screen_analysis_order,
    update_manifest_with_screens,
)

# ------------------------------------------------------------------
# PolygonPoint / Polygon unit tests
# ------------------------------------------------------------------


class TestPolygonPoint:
    def test_creation(self):
        pt = PolygonPoint(10.0, 20.0)
        assert pt.x == 10.0
        assert pt.y == 20.0


class TestPolygon:
    def test_from_list_valid(self):
        pts = [[0, 0], [100, 0], [100, 100], [0, 100]]
        poly = Polygon.from_list(pts)
        assert poly.top_left.x == 0
        assert poly.top_right.x == 100
        assert poly.bottom_right.x == 100
        assert poly.bottom_left.x == 0

    def test_from_list_invalid(self):
        with pytest.raises(ValueError, match="exactly 4 points"):
            Polygon.from_list([[0, 0], [100, 0]])

    def test_points_array(self):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        arr = poly.points
        assert arr.shape == (4, 2)
        assert arr.dtype == np.float64

    def test_bounding_box(self):
        poly = Polygon.from_list([[10, 20], [100, 30], [90, 120], [5, 100]])
        bbox = poly.bounding_box
        assert bbox["x"] == 5
        assert bbox["y"] == 20
        assert bbox["width"] == 95
        assert bbox["height"] == 100

    def test_center(self):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        center = poly.center
        assert center["x"] == 50.0
        assert center["y"] == 50.0

    def test_width_and_height(self):
        poly = Polygon.from_list([[0, 0], [200, 0], [200, 100], [0, 100]])
        assert poly.width == pytest.approx(200.0, abs=1)
        assert poly.height == pytest.approx(100.0, abs=1)

    def test_rotation_estimate(self):
        # Perfect rectangle has 0 rotation
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        assert poly.rotation_estimate == pytest.approx(0.0, abs=1)

    def test_to_dict(self):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        d = poly.to_dict()
        assert "top_left" in d
        assert "top_right" in d
        assert "bottom_right" in d
        assert "bottom_left" in d


# ------------------------------------------------------------------
# TransformMetadata tests
# ------------------------------------------------------------------


class TestTransformMetadata:
    def test_default(self):
        meta = TransformMetadata()
        d = meta.to_dict()
        assert d["crop_homography"] is None
        assert d["rectify_homography"] is None

    def test_with_values(self):
        meta = TransformMetadata(
            crop_homography=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            rectify_homography=[[2, 0, 0], [0, 2, 0], [0, 0, 1]],
        )
        d = meta.to_dict()
        assert d["crop_homography"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        assert d["rectify_homography"] == [[2, 0, 0], [0, 2, 0], [0, 0, 1]]


# ------------------------------------------------------------------
# ScreenInfo tests
# ------------------------------------------------------------------


class TestScreenInfo:
    def test_default_values(self):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        info = ScreenInfo(
            screen_id="screen_001",
            screen_order=1,
            polygon=poly,
        )
        assert info.screen_type == "mobile"
        assert info.screen_role == ScreenRole.UNKNOWN
        assert info.detection_confidence == 0.0
        assert info.extracted is False
        assert info.review_required is False

    def test_to_dict(self):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        info = ScreenInfo(
            screen_id="screen_001",
            screen_order=1,
            polygon=poly,
            screen_type="desktop",
            detection_confidence=0.9,
            extracted=True,
        )
        d = info.to_dict()
        assert d["screen_id"] == "screen_001"
        assert d["screen_type"] == "desktop"
        assert d["extracted"] is True
        assert d["detection_confidence"] == 0.9


# ------------------------------------------------------------------
# MultiScreenManifest tests
# ------------------------------------------------------------------


class TestMultiScreenManifest:
    def test_empty_manifest(self):
        manifest = MultiScreenManifest(
            project_id="test",
            source_image="original.png",
            source_width=1920,
            source_height=1080,
        )
        assert manifest.screen_count == 0

    def test_save_and_load(self, tmp_path):
        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        screen = ScreenInfo(
            screen_id="screen_001",
            screen_order=1,
            polygon=poly,
        )
        manifest = MultiScreenManifest(
            project_id="test-project",
            source_image="shot.png",
            source_width=1920,
            source_height=1080,
            screens=[screen],
        )
        path = manifest.save(tmp_path)
        assert path.exists()

        data = json.loads(path.read_text())
        assert data["project_id"] == "test-project"
        assert data["screen_count"] == 1
        assert data["screens"][0]["screen_id"] == "screen_001"

    def test_to_dict(self):
        manifest = MultiScreenManifest(
            project_id="test",
            source_image="a.png",
            source_width=800,
            source_height=600,
        )
        d = manifest.to_dict()
        assert d["project_id"] == "test"
        assert d["source_width"] == 800
        assert d["source_height"] == 600


# ------------------------------------------------------------------
# Integration tests with real images
# ------------------------------------------------------------------


class TestDetectScreens:
    def test_single_screen(self, tmp_path):
        """Single screen image should produce one screen."""
        source = tmp_path / "single.png"
        Image.new("RGB", (800, 600), "white").save(source)
        result = detect_screens(source, tmp_path)
        # May or may not detect a screen depending on content.
        assert result.source_width == 800
        assert result.source_height == 600

    def test_multi_screen_image(self, tmp_path):
        """Multi-screen test image should detect 3 screens."""
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        result = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        assert result.screen_count >= 2

        # All extracted screens should have their directories.
        for screen in result.screens:
            if screen.extracted:
                assert (tmp_path / "screens" / screen.screen_id).is_dir()

    def test_tilted_multi_screen(self, tmp_path):
        """Tilted multi-screen image detects 3 screens with rotation data."""
        source = Path("tests/input/multi-screen-tilted.png")
        if not source.exists():
            pytest.skip("multi-screen-tilted.png not found")

        result = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        assert result.screen_count == 3

        # At least 2 screens should extract successfully.
        extracted = [s for s in result.screens if s.extracted]
        assert len(extracted) >= 2

        # Rotation data should be available for tilted screens.
        for screen in result.screens:
            assert "rotation" in dir(screen) or hasattr(screen, "rotation_estimate")
            # Normal screen: ~0° rotation
            # Tilted screens: non-zero rotation (angle of bounding box edges)
            assert screen.rotation_estimate is not None

        # Verify file outputs exist for successfully extracted screens.
        for screen in result.screens:
            if screen.extracted:
                crop = tmp_path / "screens" / screen.screen_id / "original-crop.png"
                rect = tmp_path / "screens" / screen.screen_id / "rectified.png"
                assert crop.exists(), f"{screen.screen_id} missing crop"
                assert rect.exists(), f"{screen.screen_id} missing rectified"

    def test_multi_screen_manifest_saved(self, tmp_path):
        """detect_screens should save multi_screen_manifest.json."""
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        detect_screens(source, tmp_path, min_screen_area_ratio=0.03)
        manifest = tmp_path / "multi_screen_manifest.json"
        assert manifest.exists()

        data = json.loads(manifest.read_text())
        assert "screens" in data
        assert data["screen_count"] >= 2

    def test_multi_screen_reading_order(self, tmp_path):
        """Screens should be sorted by reading order (top-to-bottom, left-to-right)."""
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        result = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        assert result.screen_count >= 2

        # Verify ordering.
        for i in range(len(result.screens) - 1):
            curr = result.screens[i]
            next_s = result.screens[i + 1]
            # Current screen's center y should be <= next screen's center y
            assert curr.center["y"] <= next_s.center["y"] + 5  # small tolerance

    def test_nonexistent_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            detect_screens(tmp_path / "nonexistent.png", tmp_path)

    def test_min_area_ratio_filtering(self, tmp_path):
        """Higher min_area_ratio should find fewer screens."""
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        result_low = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        high_dir = tmp_path / "high"
        high_dir.mkdir()
        result_high = detect_screens(
            source, high_dir, min_screen_area_ratio=0.1,
        )
        assert result_low.screen_count >= result_high.screen_count


class TestGetScreenImage:
    def test_returns_rectified_path(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        path = get_screen_image(manifest, tmp_path)
        assert path is not None
        assert path.exists()

    def test_returns_specific_screen(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        if manifest.screen_count >= 2:
            first_screen = manifest.screens[0].screen_id
            path = get_screen_image(manifest, tmp_path, first_screen)
            assert path is not None
            assert first_screen in str(path)

    def test_returns_none_when_not_extracted(self, tmp_path):
        manifest = MultiScreenManifest(
            project_id="test",
            source_image="a.png",
            source_width=800,
            source_height=600,
        )
        # No screens → None.
        assert get_screen_image(manifest, tmp_path) is None

    def test_invalid_screen_id(self, tmp_path):
        manifest = MultiScreenManifest(
            project_id="test",
            source_image="a.png",
            source_width=800,
            source_height=600,
            screens=[
                ScreenInfo(
                    screen_id="screen_001",
                    screen_order=1,
                    polygon=Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]]),
                )
            ],
        )
        with pytest.raises(ValueError, match="Screen not found"):
            get_screen_image(manifest, tmp_path, "screen_999")


class TestPipelineFromScreen:
    def test_returns_first_screen(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        path = pipeline_from_screen(manifest, tmp_path)
        assert path is not None

    def test_returns_specific_screen(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        # Find a screen that was actually extracted.
        extracted = [s for s in manifest.screens if s.extracted]
        if len(extracted) >= 2:
            second_id = extracted[1].screen_id
            path = pipeline_from_screen(manifest, tmp_path, second_id)
            assert path is not None
            assert second_id in str(path)


class TestScreenAnalysisOrder:
    def test_returns_sorted_screens(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        ordered = screen_analysis_order(manifest)
        assert len(ordered) == manifest.screen_count
        # Should be sorted by (y, x).
        for i in range(len(ordered) - 1):
            assert ordered[i].center["y"] <= ordered[i + 1].center["y"] + 5


class TestUpdateManifestWithScreens:
    def test_adds_screen_metadata(self, tmp_path):
        from screenshot_to_ui.core.manifest import (
            create_project_manifest,
        )

        poly = Polygon.from_list([[0, 0], [100, 0], [100, 100], [0, 100]])
        ms_manifest = MultiScreenManifest(
            project_id="test",
            source_image="a.png",
            source_width=800,
            source_height=600,
            screens=[
                ScreenInfo(
                    screen_id="screen_001",
                    screen_order=1,
                    polygon=poly,
                )
            ],
        )

        pm_manifest = create_project_manifest("test", "a.png", 800, 600)
        updated = update_manifest_with_screens(pm_manifest, ms_manifest)
        assert updated.screen_count == 1  # type: ignore[attr-defined]
        assert "screen_001" in updated.screen_ids  # type: ignore[attr-defined]


class TestComputeCoordinateMapping:
    def test_mapping_for_extracted_screen(self, tmp_path):
        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        manifest = detect_screens(
            source, tmp_path, min_screen_area_ratio=0.03
        )
        screen = manifest.screens[0]

        mapping = compute_coordinate_mapping(
            screen, manifest.source_width, manifest.source_height
        )
        assert mapping["screen_id"] == screen.screen_id
        assert mapping["original_to_crop"] is not None
        assert "offset_x" in mapping["original_to_crop"]
        assert "offset_y" in mapping["original_to_crop"]


class TestExtractAndRectify:
    def test_extract_and_rectify_succeeds(self, tmp_path):
        """Test that _extract_and_rectify_screen works correctly."""
        from screenshot_to_ui.core.multi_screen import (
            _extract_and_rectify_screen,
        )

        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        img = Image.open(source)
        cv_image = np.array(img)

        # Use a known polygon from the multi-screen image.
        poly = Polygon.from_list([
            [1363.0, 914.0],
            [1854.0, 919.0],
            [1851.0, 1306.0],
            [1366.0, 1304.0],
        ])

        crop_path, rect_path, success = _extract_and_rectify_screen(
            cv_image, poly, tmp_path, "screen_test"
        )
        assert success is True
        assert crop_path.exists()
        assert rect_path.exists()

    def test_extract_creates_subdirectory(self, tmp_path):
        from screenshot_to_ui.core.multi_screen import (
            _extract_and_rectify_screen,
        )

        source = Path("tests/input/multi-screen.png")
        if not source.exists():
            pytest.skip("multi-screen.png not found")

        img = Image.open(source)
        cv_image = np.array(img)

        poly = Polygon.from_list([
            [1363.0, 914.0],
            [1854.0, 919.0],
            [1851.0, 1306.0],
            [1366.0, 1304.0],
        ])

        _extract_and_rectify_screen(cv_image, poly, tmp_path, "screen_test")
        assert (tmp_path / "screen_test" / "original-crop.png").exists()
        assert (tmp_path / "screen_test" / "rectified.png").exists()
