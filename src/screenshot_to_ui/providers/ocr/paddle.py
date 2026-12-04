"""PaddleOCR provider (optional, heavy dependency).

Installed only when the user explicitly requests it via ``--provider paddle``
or when ``config/geometry.yaml`` lists it as preferred and it is already
installed.  Returns an empty list when the library is unavailable.
"""

from __future__ import annotations

from pathlib import Path

from screenshot_to_ui.providers.ocr.base import OCRProvider, OCRText


class PaddleOCRProvider(OCRProvider):
    """Text detection via PaddleOCR."""

    PROVIDER_NAME = "paddle"

    def detect_text(self, image_path: Path) -> list[OCRText]:
        try:
            from paddleocr import PaddleOCR  # type: ignore[import-untyped]
        except ImportError:
            return []  # PaddleOCR not installed

        try:
            ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
            result = ocr.ocr(str(image_path), cls=True)
            texts: list[OCRText] = []
            if result and result[0]:
                for line in result[0]:
                    box = line[0]  # [x1,y1, x2,y2, x3,y3, x4,y4]
                    text_str = line[1][0]
                    conf = line[1][1]
                    # Convert polygon to bounding rect.
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    texts.append(
                        OCRText(
                            text=text_str,
                            x=min(xs),
                            y=min(ys),
                            width=max(xs) - min(xs),
                            height=max(ys) - min(ys),
                            confidence=conf,
                        )
                    )
            return texts
        except Exception:  # noqa: BLE001
            return []
