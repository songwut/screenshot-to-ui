"""Shared typed models for the pipeline documents.

The project manifest (``core/manifest.py``) and the analysis documents
(``core/decomposition.py``) share these value types so that one definition
stays the source of truth.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Bounds(BaseModel):
    """A rectangle in source-image pixel space as ``x, y, width, height``."""

    model_config = ConfigDict(extra="forbid")

    x: int
    y: int
    width: int = Field(gt=0)
    height: int = Field(gt=0)

    @field_validator("x", "y", "width", "height", mode="before")
    @classmethod
    def _reject_wrong_shapes(cls, value: Any) -> Any:
        # Guard against a bounds array arriving for a single coordinate.
        if isinstance(value, (list, tuple)):
            raise TypeError("Expected a number, got a sequence")
        return value

    @classmethod
    def from_list(cls, values: list[float]) -> Bounds:
        if len(values) != 4:
            raise ValueError("Bounds must contain [x, y, width, height]")
        return cls(
            x=int(values[0]),
            y=int(values[1]),
            width=int(values[2]),
            height=int(values[3]),
        )

    @classmethod
    def from_document(cls, value: Any) -> Bounds:
        """Build from either ``[x, y, width, height]`` or an object form."""
        if isinstance(value, Mapping):
            return cls.model_validate(value)
        return cls.from_list(value)


DecompositionMethod = Literal["svg-native", "raster", "shared"]


class ComponentSpec(BaseModel):
    """One component in the decomposed layout (``analysis/decomposition.json``)."""

    model_config = ConfigDict(extra="allow")

    id: str
    name: str = ""
    type: str = "other"
    parent_id: str | None = None
    children: list[str] = Field(default_factory=list)
    source_layout_bounds: Bounds
    source_visual_bounds: Bounds | None = None
    source_crop_bounds: Bounds | None = None
    normalized_layout_bounds: list[float] | None = None
    normalized_visual_bounds: list[float] | None = None
    z_index: int = 0
    dependencies: list[str] = Field(default_factory=list)
    needs_context: bool = False
    generation_method: DecompositionMethod = "svg-native"
    mode_override: Literal["EXACT", "DESIGN", "HYBRID"] | None = None
    confidence: float | None = None
    content: str | None = None
    font_size: float | None = None
    color: str | None = None
    font_weight: str | int | None = None
    shared_with: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _bounds_from_arrays(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for key in (
            "source_layout_bounds",
            "source_visual_bounds",
            "source_crop_bounds",
        ):
            if isinstance(data.get(key), (list, tuple)):
                data[key] = Bounds.from_list(data[key]).model_dump()
        return data


class Decomposition(BaseModel):
    """Parsed ``analysis/decomposition.json`` document."""

    model_config = ConfigDict(extra="allow")

    analysis_mode: Literal["EXACT", "DESIGN", "HYBRID"] | None = None
    components: list[ComponentSpec] = Field(default_factory=list)

    @property
    def mode(self) -> str | None:
        return self.analysis_mode
