"""Base class and data models for OCR providers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class OCRText:
    """A single text region detected by an OCR provider."""

    text: str
    x: float  # top-left X in original-image pixels
    y: float  # top-left Y in original-image pixels
    width: float
    height: float
    confidence: float  # 0.0 - 1.0


class OCRProvider(Protocol):
    """Interface that every OCR provider must implement."""

    def detect_text(self, image_path: Path) -> list[OCRText]:
        """Detect text regions in *image_path*, returning results in the
        original-image coordinate system (top-left = 0,0).

        Returns an empty list when no text is found or the provider is
        unavailable.  The caller records which provider was actually used.
        """
