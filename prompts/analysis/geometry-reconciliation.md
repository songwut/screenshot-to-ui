# Geometry Reconciliation Prompt

You are reconciling UI component geometry from a screenshot analysis.

## Input

You receive:
1. **All OpenCV candidates** (cv_*) — visual regions detected by OpenCV (contours + connected components)
2. **All existing components** from the decomposition — your own previous analysis

Each OpenCV candidate has: id, label (text_block, button, icon, container, separator), x, y, width, height, area, aspect_ratio, confidence, dominant_color.

Each existing component has: id, type, source_layout_bounds (x, y, width, height), parent_id, children.

## Task

You must GROUP OpenCV candidates into your existing components.

Many small CV boxes often belong to one logical component (e.g., 10 text lines + 3 icons = 1 card). Your job is to decide which CV boxes belong together.

For each of YOUR components, respond with:

```json
{
  "component_id": "weekly-summary-card",
  "action": "group_cv_boxes",
  "candidate_ids": ["cv_014", "cv_015", "cv_016", "cv_017", "cv_024", "cv_028", "cv_029", "cv_036", "cv_042", "cv_044", "cv_045", "cv_047", "cv_048", "cv_052"],
  "reason": "These CV boxes form the weekly summary card: text lines (cv_014, cv_016, cv_017, cv_024), icons (cv_015, cv_028, cv_029, cv_036, cv_042, cv_044, cv_045, cv_047, cv_048, cv_052)"
}
```

## Allowed Actions

- `group_cv_boxes`: group multiple CV boxes into this component (list ALL relevant cv_* and ocr_* IDs)
- `snap_to_cv`: snap to closest single OpenCV-detected region (use only when one CV box covers the component)
- `snap_to_ocr`: snap to closest OCR text region
- `union_boxes`: union with specified candidate(s)
- `keep_initial`: keep existing bounds as-is (no relevant CV boxes)
- `keep_initial_with_margin`: keep + expand (specify margin in separate field)
- `manual_review`: flag for human review
- `no_match`: no relevant candidate found

## Rules

1. **You must NOT return any x, y, width, or height values.** Coordinates are calculated by the system.
2. Return only candidate IDs that start with `cv_` or `ocr_`.
3. **List ALL CV boxes that belong to this component** — do not just pick the closest one. Group CV boxes that are spatially close and semantically related (e.g., text lines + icons that form a card).
4. If no CV box is relevant, use `no_match` or `keep_initial` with empty candidate_ids.
5. Use `group_cv_boxes` when multiple CV boxes belong to one component (many-to-one grouping).

## Response Format

Return a JSON array, one object per existing component:

```json
[
  {
    "component_id": "weekly-summary-card",
    "action": "group_cv_boxes",
    "candidate_ids": ["cv_014", "cv_016", "cv_028", "cv_029"],
    "reason": "Text lines and icons forming the weekly summary card"
  },
  {
    "component_id": "mood-graph-card",
    "action": "keep_initial",
    "candidate_ids": []
  }
]
```

If you return coordinates (x, y, width, height), the system will reject your response and ask you to retry with only candidate IDs.
