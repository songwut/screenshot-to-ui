# SVG RULES — STRUCTURE AND NORMALIZATION CONTRACT

This file defines SVG structure and authoring rules only.

Mode behaviour (EXACT / DESIGN / HYBRID) lives in
`prompts/system/analysis-modes.md`. Follow the confirmed project
analysis_mode; do not redefine it here.

## Standalone component contract

Every component must be a standalone SVG with:

- SVG namespace `http://www.w3.org/2000/svg`.
- Explicit `width`, `height` and `viewBox`.
- Component-local coordinates beginning at `(0,0)`.
- Stable semantic IDs.
- Logical groups/layers.
- Editable text wherever possible.
- No `<script>`, event-handler attributes, `<foreignObject>` or external
  resources.
- No embedded screenshot or raster substitute for the reconstruction.

## Geometry

- Component-local origin is `(0,0)`.
- `viewBox` matches the assigned component dimensions.
- Do not use padded crop dimensions as the `viewBox`.
- Preserve measured proportions and visual overflow.
- Do not fill unused space.
- Screen-level placement is owned by the manifest/decomposition data, not the
  component SVG.

Keep the three bounds distinct:

| Bound | Meaning |
|---|---|
| `layout_bounds` | Logical layout area occupied by the component. |
| `visual_bounds` | Visible area, including overflow. |
| `crop_bounds` | Image crop region used for generation (may include padding). |

Crop padding must never change the component's `viewBox`.

## Structural normalization vs design normalization

Structural SVG normalization (allowed for every mode):

- XML cleanup and namespace validation.
- Stable ID validation.
- Group organization.
- Attribute consistency.
- SVG structural validation.

Design normalization (spacing, padding, grid, typography, geometry changes):

- Belongs to DESIGN mode.
- In HYBRID it creates proposals or separate variants only.
- It must never be applied silently by the structural normalizer.
- It must never overwrite source geometry or source tokens.

## Text

- Preserve supplied OCR text exactly.
- Do not silently correct spelling.
- Do not invent missing text.
- Record font uncertainty.

## Validation

Reject invalid SVG before assembly. Python owns validation, placement,
assembly and rendering; the LLM only authors component SVG inside these
contracts.
