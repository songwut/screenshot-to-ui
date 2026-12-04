"""Segmentation providers.

Default is ``DisabledSegmentation`` (returns empty list, records that segmentation
is not implemented in Phase 2.1).  SAM / OmniParser are **not** implemented.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SegRegion:
    """A region detected by a segmentation provider."""

    label: str
    x: float
    y: float
    width: float
    height: float
    confidence: float


class SegregationProvider:
    """Interface that every segmentation provider must implement."""

    def detect_regions(self, image_path: Path) -> list[SegRegion]:
        """Detect segmentation regions in *image_path*.

        Returns an empty list when the provider is unavailable or not implemented.
        """


class DisabledSegmentation(SegregationProvider):
    """No-op provider.  Segmentation is not implemented in Phase 2.1."""

    PROVIDER_NAME = "disabled"

    def detect_regions(self, image_path: Path) -> list[SegRegion]:
        return []


def create_segmentation_provider(
    name: str = "disabled",
) -> tuple[SegregationProvider, str | None]:
    """Return (provider, failure_reason).  Always returns disabled in 2.1."""
    if name != "disabled":
        return None, f"segmentation provider '{name}' is not implemented in Phase 2.1"
    return DisabledSegmentation(), None
