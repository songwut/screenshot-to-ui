# Geometry Reconciliation Prompt

You are reconciling UI component geometry from a screenshot analysis.

## Input

You receive a list of ambiguous components (matched by IoU < 0.5 for text, < 0.7 for containers). For each, you see:

- The component's **ID** and its original (proposed) bounds
- Available **candidate IDs** from OpenCV (cv_*) and OCR (ocr_*)
- Candidate metadata: label, area, aspect ratio, dominant color

## Task

For each ambiguous component, respond with:

```json
{
  "component_id": "component_001",
  "action": "snap_to_cv",
  "candidate_ids": ["cv_042"]
}
```

## Allowed Actions

- `snap_to_cv`: snap to closest OpenCV-detected region
- `snap_to_ocr`: snap to closest OCR text region
- `union_boxes`: union with specified candidate(s)
- `keep_initial`: keep existing bounds as-is
- `keep_initial_with_margin`: keep + expand (specify margin in separate field)
- `manual_review`: flag for human review
- `no_match`: no relevant candidate found

## Rules

1. **You must NOT return any x, y, width, or height values.** Coordinates are calculated by the system.
2. Return only candidate IDs that start with `cv_` or `ocr_`.
3. If multiple candidates are relevant, use `union_boxes` and list all of them.
4. If no candidate is relevant, use `no_match` or `keep_initial`.

## Response Format

Return a JSON array of objects, one per ambiguous component:

```json
[
  {
    "component_id": "component_001",
    "action": "snap_to_cv",
    "candidate_ids": ["cv_042"]
  },
  {
    "component_id": "component_002",
    "action": "keep_initial",
    "candidate_ids": []
  }
]
```

If you return coordinates (x, y, width, height), the system will reject your response and ask you to retry with only candidate IDs.
