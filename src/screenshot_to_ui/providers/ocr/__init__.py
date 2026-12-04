"""Pluggable providers for OCR and segmentation."""

from __future__ import annotations

from screenshot_to_ui.providers.ocr.base import OCRProvider

__all__ = ["OCRProvider", "create_ocr_provider"]
