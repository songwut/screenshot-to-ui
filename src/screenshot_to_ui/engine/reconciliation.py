"""LLM-based geometry reconciliation for Phase 2.1.

The LLM **selects candidate IDs and actions only** — it must **never** return
x/y/width/height.  All coordinates are calculated by Python.

Allowed actions:
  - ``snap_to_cv``: snap to closest OpenCV candidate
  - ``snap_to_ocr``: snap to closest OCR text region
  - ``union_boxes``: union with specified candidate(s)
  - ``keep_initial``: keep existing bounds as-is
  - ``keep_initial_with_margin``: keep + expand by margin (within limits)
  - ``manual_review``: flag for human review
  - ``no_match``: no relevant candidate found

If the LLM returns coordinates, the response is **rejected** and a correction
loop requests an ID-only response.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from screenshot_to_ui.engine.calculator import (
    Bounds,
    apply_margin,
    clamp_in_image,
    compute_union,
)
from screenshot_to_ui.imaging.detector import CVCandidate
from screenshot_to_ui.providers.ocr.base import OCRText


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """A single component's reconciliation result."""

    component_id: str
    action: str  # one of the allowed actions
    candidate_ids: list[str] = field(default_factory=list)
    margin_pixels: int = 0
    new_bounds: list[float] | None = None  # computed by Python, never from LLM
    python_validated: bool = False
    rejection_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    """All reconciliation results for a refinement run."""

    results: list[ReconciliationResult] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def rejected(self) -> list[str]:
        return [r.component_id for r in self.results if r.rejection_reason]

    @property
    def needs_llm(self) -> list[str]:
        return [r.component_id for r in self.results if r.action == "manual_review"]


ALLOWED_ACTIONS = {
    "snap_to_cv",
    "snap_to_ocr",
    "union_boxes",
    "group_cv_boxes",
    "keep_initial",
    "keep_initial_with_margin",
    "manual_review",
    "no_match",
}


def validate_llm_response(
    response: dict,
    component: dict,
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    image_width: int,
    image_height: int,
    max_margin: int = 16,
) -> ReconciliationResult:
    """Validate and compute bounds for an LLM reconciliation response.

    The LLM response is a dict with:
      - component_id (str)
      - action (str, one of ALLOWED_ACTIONS)
      - candidate_ids (list[str])
      - margin_pixels (int, optional, only for keep_initial_with_margin)

    If the LLM returns x/y/width/height → **reject** and request correction.

    Returns a ReconciliationResult with computed bounds (Python only).
    """
    comp_id = component.get("id", "?")
    action = response.get("action", "").lower().strip()
    candidate_ids = response.get("candidate_ids", [])

    # --- Reject if action is not allowed ---
    if action not in ALLOWED_ACTIONS:
        return ReconciliationResult(
            component_id=comp_id,
            action=action,
            rejection_reason=f"invalid action: {action!r}. Allowed: {sorted(ALLOWED_ACTIONS)}",
            python_validated=False,
        )

    # --- Reject if LLM leaked coordinates ---
    for key in ("x", "y", "width", "height", "bounds", "bbox"):
        if key in response and key not in ("margin_pixels",):
            return ReconciliationResult(
                component_id=comp_id,
                action=action,
                rejection_reason=f"LLM returned coordinates ({key}) — only candidate IDs allowed",
                python_validated=False,
            )

    # --- Validate candidate IDs exist ---
    all_candidate_ids = {c.candidate_id for c in cv_candidates} | {f"ocr_{i+1:03d}" for i in range(len(ocr_texts))}
    invalid_candidates = [cid for cid in candidate_ids if cid not in all_candidate_ids]

    if invalid_candidates:
        return ReconciliationResult(
            component_id=comp_id,
            action=action,
            candidate_ids=candidate_ids,
            rejection_reason=f"unknown candidate IDs: {invalid_candidates}",
            python_validated=False,
        )

    # --- Compute bounds (Python only) ---
    proposed = component.get("source_layout_bounds")
    if not proposed:
        return ReconciliationResult(
            component_id=comp_id,
            action=action,
            rejection_reason="no source_layout_bounds found",
            python_validated=False,
        )
    # Accept either [x, y, width, h] list or {"x":.., "y":..} dict.
    if isinstance(proposed, dict):
        proposed_box = Bounds.from_list(
            [proposed.get("x", 0), proposed.get("y", 0),
             proposed.get("width", 0), proposed.get("height", 0)]
        )
    else:
        proposed_box = Bounds.from_list(proposed)

    if action == "keep_initial":
        computed = proposed_box
    elif action == "keep_initial_with_margin":
        margin = int(response.get("margin_pixels", 0))
        effective_margin = min(margin, max_margin)
        computed = apply_margin(proposed_box, effective_margin, image_width, image_height)
    elif action == "snap_to_cv":
        computed = _snap_to_candidate(candidate_ids, cv_candidates, proposed_box)
    elif action == "snap_to_ocr":
        computed = _snap_to_candidate(candidate_ids, ocr_texts, proposed_box)
    elif action == "union_boxes":
        computed = _union_with_candidates(candidate_ids, cv_candidates, ocr_texts, proposed_box)
    elif action == "group_cv_boxes":
        # Group multiple CV boxes into one component — compute union of all listed boxes.
        computed = _union_with_candidates(candidate_ids, cv_candidates, ocr_texts, proposed_box)
    elif action in ("manual_review", "no_match"):
        computed = proposed_box
    else:
        return ReconciliationResult(
            component_id=comp_id,
            action=action,
            rejection_reason=f"unhandled action: {action}",
            python_validated=False,
        )

    # --- Final validation ---
    computed = clamp_in_image(computed, image_width, image_height)

    return ReconciliationResult(
        component_id=comp_id,
        action=action,
        candidate_ids=candidate_ids,
        margin_pixels=int(response.get("margin_pixels", 0)) if action == "keep_initial_with_margin" else 0,
        new_bounds=computed.to_list(),
        python_validated=True,
    )


def _snap_to_candidate(
    candidate_ids: list[str],
    all_candidates: list[CVCandidate] | list[OCRText],
    proposed: Bounds,
) -> Bounds:
    """Snap to the closest candidate by the given provider type."""

    # Build lookup: CV candidates use candidate_id; OCR texts use ocr_NNN index.
    lookup: dict[str, object] = {}
    for c in all_candidates:
        if hasattr(c, "candidate_id"):
            lookup[c.candidate_id] = c
        else:
            idx = all_candidates.index(c)
            lookup[f"ocr_{idx + 1:03d}"] = c

    matching = [lookup[k] for k in candidate_ids if k in lookup]
    if not matching:
        return proposed

    # Pick the one with highest area.
    best = max(matching, key=lambda c: c.width * c.height)
    return Bounds(best.x, best.y, best.width, best.height)


def _union_with_candidates(
    candidate_ids: list[str],
    cv_candidates: list[CVCandidate],
    ocr_texts: list[OCRText],
    proposed: Bounds,
) -> Bounds:
    """Compute union of proposed + all specified candidates."""

    # Build lookup: CV uses candidate_id; OCR uses ocr_NNN index.
    cv_lookup: dict[str, CVCandidate] = {c.candidate_id: c for c in cv_candidates}
    ocr_lookup: dict[str, OCRText] = {f"ocr_{i+1:03d}": o for i, o in enumerate(ocr_texts)}

    boxes = [proposed]
    for cid in candidate_ids:
        if cid in cv_lookup:
            c = cv_lookup[cid]
            boxes.append(Bounds(c.x, c.y, c.width, c.height))
        elif cid in ocr_lookup:
            o = ocr_lookup[cid]
            boxes.append(Bounds(o.x, o.y, o.width, o.height))

    return compute_union(boxes)
