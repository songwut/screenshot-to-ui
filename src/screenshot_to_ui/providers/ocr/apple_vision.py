"""macOS Vision framework OCR via Swift subprocess.

Uses a built-in Swift script to call VNRecognizeTextRequest on macOS.  Falls
back to an empty list when Swift is not available — the caller records the
failure instead of crashing.

The Swift script returns normalized [0,1] coordinates; the Python provider
scales them to the original image dimensions.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from screenshot_to_ui.providers.ocr.base import OCRProvider, OCRText

_VISION_SWIFT = Path(__file__).parent / "vision_ocr.swift"


class AppleVisionOCR(OCRProvider):
    """Text detection using CoreML / Vision framework on macOS via Swift."""

    PROVIDER_NAME = "apple_vision"

    def detect_text(self, image_path: Path) -> list[OCRText]:
        """Run the Vision OCR Swift script on *image_path*."""
        swift_path = _VISION_SWIFT
        if not swift_path.is_file():
            return []  # Swift script not found

        try:
            # Get image dimensions for coordinate scaling.
            from PIL import Image as PILImage
            with PILImage.open(str(image_path)) as img:
                width, height = img.size

            result = subprocess.run(  # noqa: PLW1510
                ["swift", str(swift_path), str(image_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            output = result.stdout.strip()
            if not output or output == "[]":
                return []
            items = json.loads(output)
            texts: list[OCRText] = []
            for item in items:
                texts.append(
                    OCRText(
                        text=item["text"],
                        x=item["x"] * width,
                        y=item["y"] * height,
                        width=item["width"] * width,
                        height=item["height"] * height,
                        confidence=item["confidence"],
                    )
                )
            return texts
        except Exception:  # noqa: BLE001
            return []
