from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict


class Bounds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: int
    y: int
    width: int = Field(gt=0)
    height: int = Field(gt=0)

    @classmethod
    def from_list(cls, values: list[int]) -> "Bounds":
        if len(values) != 4:
            raise ValueError("Bounds must contain [x, y, width, height]")
        return cls(x=values[0], y=values[1], width=values[2], height=values[3])


class Component(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    type: str
    parent_id: str | None = None
    children: list[str] = []
    layout_bounds: Bounds
    visual_bounds: Bounds
    crop_bounds: Bounds
    z_index: int = 0
    dependencies: list[str] = []
    needs_context: bool = False
    generation_method: str = "svg-native"


class LayoutManifest(BaseModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    components: list[Component]


def load_manifest(path: Path) -> LayoutManifest:
    return LayoutManifest.model_validate_json(path.read_text(encoding="utf-8"))
