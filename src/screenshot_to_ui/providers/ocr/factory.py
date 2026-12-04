"""Factory to create the best available OCR provider."""

from __future__ import annotations

from screenshot_to_ui.providers.ocr.base import OCRProvider
from screenshot_to_ui.providers.ocr.paddle import PaddleOCRProvider
from screenshot_to_ui.providers.ocr.tesseract import TesseractOCR


def _get_platform() -> str:
    import platform

    return platform.system().lower()


def create_ocr_provider(
    name: str = "auto",
    config: dict | None = None,
) -> tuple[OCRProvider | None, str | None]:
    """Return (provider, failure_reason).

    * ``name == "auto"`` — picks the best available provider for this platform.
    * ``name`` matching a provider key — returns that provider, or a failure
      string when it is not available.

    The caller records the actual provider name and any failure reason in the
    geometry report.
    """
    config = config or {}
    platform_name = _get_platform()

    # Resolve provider name.
    if name == "auto":
        if platform_name == "darwin":
            name = "apple_vision"
        else:
            name = "tesseract"

    name = name.lower().strip()
    providers: dict[str, OCRProvider] = {
        "tesseract": TesseractOCR(),
        "paddle": PaddleOCRProvider(),
    }

    # Try apple_vision only on macOS (platform check).
    if name == "apple_vision" and platform_name == "darwin":
        try:
            # Probe: try importing PyObjC to see if Vision is available.
            from Vision import VNRecognizeTextRequest  # noqa: F401

            from screenshot_to_ui.providers.ocr.apple_vision import (
                AppleVisionOCR,
            )

            return AppleVisionOCR(), None
        except ImportError:
            return None, "apple_vision: pyobjc-framework-Vision not installed"

    provider = providers.get(name)
    if provider is not None:
        return provider, None
    return None, f"unknown or unavailable OCR provider: {name}"
