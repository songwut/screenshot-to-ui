"""Tesseract OCR provider.

Uses the ``tesseract`` CLI (already installed via homebrew on this machine)
through the ``pytesseract`` wrapper.  Returns an empty list when the binary
is not found.
"""

from __future__ import annotations

from pathlib import Path

from screenshot_to_ui.providers.ocr.base import OCRProvider, OCRText


class TesseractOCR(OCRProvider):
    """Text detection via Tesseract CLI."""

    PROVIDER_NAME = "tesseract"

    def detect_text(self, image_path: Path) -> list[OCRText]:
        try:
            import pytesseract
            from PIL import Image
        except ImportError:
            return []  # pytesseract not installed

        try:
            img = Image.open(str(image_path))
            data = pytesseract.image_to_data(
                img, output_type=pytesseract.Output.DICT
            )
            texts: list[OCRText] = []
            for i in range(len(data["text"])):
                box_text = data["text"][i].strip()
                if not box_text:
                    continue
                texts.append(
                    OCRText(
                        text=box_text,
                        x=float(data["left"][i]),
                        y=float(data["top"][i]),
                        width=float(data["width"][i]),
                        height=float(data["height"][i]),
                        confidence=float(data["conf"][i]) / 100.0,
                    )
                )
            return texts
        except Exception:  # noqa: BLE001
            return []
