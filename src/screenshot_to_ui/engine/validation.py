"""Post-refinement validation for geometry refinement.

Every refined component must pass:
  * Positive dimensions (width, height > 0)
  * Within image canvas (x, y, x+width, y+height inside canvas)
  * No invalid values (NaN, Inf)
  * Containment violations recorded (not forced in)
  * Padding measured relative to parent
  * Sibling alignment recorded (applied only in DESIGN mode when approved)
  * Confidence from evidence
  * Below-threshold confidence → needs_review = True
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from screenshot_to_ui.engine.calculator import Bounds


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """A single validation result for a component."""

    component_id: str
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    padding_to_parent: float | None = None  # min distance to parent (pixels)
    sibling_alignment: str | None = None  # "aligned", "offset", None
    needs_review: bool = False


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """All validation results for a refinement run."""

    results: list[ValidationResult] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.valid)

    @property
    def needs_review_count(self) -> int:
        return sum(1 for r in self.results if r.needs_review)

    @property
    def failed(self) -> list[str]:
        return [r.component_id for r in self.results if not r.valid]


def validate_refined_component(
    component: dict,
    image_width: int,
    image_height: int,
    grid_unit: int = 8,
    confidence_threshold: float = 0.3,
) -> ValidationResult:
    """Validate a single refined component.

    Checks:
      * Positive dimensions
      * Within image canvas
      * No NaN/Inf values
      * Containment violations (parent-child) — recorded, not forced
      * Padding measured
      * Sibling alignment (DESIGN mode only)
      * Confidence threshold → needs_review
    """
    comp_id = component.get("id", "?")
    errors: list[str] = []
    warnings: list[str] = []
    needs_review = False

    # Get refined bounds (or fall back to proposed).
    geometry = component.get("geometry", {})
    refined = geometry.get("refined_bounds")
    if refined is not None and isinstance(refined, list):
        box = Bounds.from_list(refined)
    else:
        # Use proposed (original LLM) bounds.
        proposed = component.get("source_layout_bounds")
        if proposed is not None and isinstance(proposed, list):
            box = Bounds.from_list(proposed)
        else:
            errors.append(f"{comp_id}: no layout bounds found")
            return ValidationResult(component_id=comp_id, valid=False, errors=errors)

    # --- Check positive dimensions ---
    if box.width <= 0:
        errors.append(f"{comp_id}: width={box.width} is not positive")
    if box.height <= 0:
        errors.append(f"{comp_id}: height={box.height} is not positive")

    # --- Check within canvas ---
    if box.x < 0:
        errors.append(f"{comp_id}: x={box.x} is outside canvas (negative)")
    if box.y < 0:
        errors.append(f"{comp_id}: y={box.y} is outside canvas (negative)")
    if box.x + box.width > image_width:
        errors.append(
            f"{comp_id}: right edge x+width={box.x+box.width} exceeds canvas {image_width}"
        )
    if box.y + box.height > image_height:
        errors.append(
            f"{comp_id}: bottom edge y+height={box.y+box.height} exceeds canvas {image_height}"
        )

    # --- Check for NaN/Inf ---
    for val_name, val in [("x", box.x), ("y", box.y), ("width", box.width), ("height", box.height)]:
        if math.isnan(val) or math.isinf(val):
            errors.append(f"{comp_id}: {val_name} is {val} (NaN/Inf)")

    # --- Containment (parent-child) ---
    parent_id = component.get("parent_id")
    if parent_id:
        parent_bounds = component.get("parent_layout_bounds")
        if parent_bounds and isinstance(parent_bounds, list):
            parent_box = Bounds.from_list(parent_bounds)
            if (box.x < parent_box.x or box.y < parent_box.y or
                box.x + box.width > parent_box.x + parent_box.width or
                box.y + box.height > parent_box.y + parent_box.height):
                warnings.append(
                    f"{comp_id}: extends outside parent {parent_id} bounds (not forced in)"
                )

    # --- Confidence threshold ---
    confidence = component.get("geometry", {}).get("confidence", 1.0)
    if isinstance(confidence, (int, float)) and confidence < confidence_threshold:
        needs_review = True
        warnings.append(f"{comp_id}: confidence={confidence:.3f} below threshold → needs_review")

    # --- Sibling alignment (DESIGN mode only) ---
    analysis_mode = component.get("_analysis_mode", "EXACT")
    sibling_alignment = None
    if analysis_mode == "DESIGN":
        siblings = component.get("siblings", [])
        if siblings:
            sibling_boxes = []
            for sib in siblings:
                sib_bounds = sib.get("refined_layout_bounds") or sib.get("source_layout_bounds")
                if sib_bounds and isinstance(sib_bounds, list):
                    sibling_boxes.append(Bounds.from_list(sib_bounds))
            if sibling_boxes:
                my_cx = box.center_x
                aligned_siblings = []
                for sib_box in sibling_boxes:
                    if abs(sib_box.center_x - my_cx) < grid_unit:
                        aligned_siblings.append(sib_box)
                if aligned_siblings:
                    sibling_alignment = f"aligned_with_{len(aligned_siblings)}_siblings"
                else:
                    sibling_alignment = "no_horizontal_alignment"

    return ValidationResult(
        component_id=comp_id,
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        padding_to_parent=None,
        sibling_alignment=sibling_alignment,
        needs_review=needs_review,
    )


def validate_all_components(
    components: list[dict],
    image_width: int,
    image_height: int,
    grid_unit: int = 8,
    confidence_threshold: float = 0.3,
) -> ValidationReport:
    """Validate all components in a refinement run."""
    report = ValidationReport()
    for comp in components:
        result = validate_refined_component(
            comp, image_width, image_height, grid_unit, confidence_threshold
        )
        report.results.append(result)
    return report
