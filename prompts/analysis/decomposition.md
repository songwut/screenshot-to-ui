# TASK: COMPONENT DECOMPOSITION

Split the screenshot into independent reconstruction tasks.

Inputs:
- Screenshot analysis.
- Confirmed analysis_mode.
- Source design tokens.
- Normalized design tokens, when applicable.

## Component Types

region, container, card, navigation, header, button, text, icon, chart, image, decoration, other.

## General Rules

- Unique stable semantic IDs.
- Avoid excessive micro-components.
- Keep parent-child relationships explicit.
- Identify overlaps and context dependencies.
- Use source pixel coordinates as the original geometry reference.
- layout_bounds, visual_bounds and crop_bounds are [x,y,width,height].
- Every source_*_bounds value is measured in the original screenshot's pixel
  coordinates, from the full unrescaled image (origin at the top-left corner).
  Never express them in viewport units, percentages or a downscaled space.
  The layout bounds must fit entirely inside the canvas.
- Include z_index, dependencies, needs_context and generation_method.
- Do not generate SVG.
- Preserve component identity across rebuilds.

## Mode Policy
Follow `prompts/system/analysis-modes.md`.
The confirmed project analysis_mode is authoritative.
Do not redefine or override mode rules here.

## Generation Method

Pick exactly one of these values per component:

- `svg-native`: reconstruct as editable SVG. Use for icons, text, buttons,
  simple shapes, cards, dividers and charts.
- `raster`: keep the crop as a bitmap. Use for photographs, avatars, complex
  painted or illustrated artwork, and large textured backgrounds that cannot be
  reconstructed economically with SVG primitives.

Never invent other values.

## Geometry Fields

- source_layout_bounds
- source_visual_bounds
- source_crop_bounds
- normalized_layout_bounds (optional)
- normalized_visual_bounds (optional)

All bounds use [x,y,width,height].
- source_*_bounds are integers in original-image pixels (0,0 = top-left corner
  of the full screenshot). Do not rescale, downscale or round to percentages.
- visual/crop bounds must contain the layout bounds.
- normalized_*_bounds are fractions of the canvas in [0,1].
- A child component must sit inside its parent's layout bounds.

## Typography Fields

For every component of type `text` (and any component whose visible content is
text, e.g. buttons with labels), report:

- `content`: the exact rendered text (from OCR), or null.
- `font_size`: the rendered height of one line of text in source pixels, or null.
- `color`: the text color as a hex string like `#1F2937`, or null.
- `font_weight`: one of "normal", "bold" or a numeric weight, or null.

Measure what is rendered; do not guess. Leave all four null when the component
has no readable text.

## Output

Return valid JSON only.

{
  "analysis_mode": "HYBRID",
  "components": [
    {
      "id": "card-001",
      "name": "metric-card",
      "type": "card",
      "parent_id": null,
      "children": [],
      "source_layout_bounds": [0,0,100,100],
      "source_visual_bounds": [0,0,100,100],
      "source_crop_bounds": [0,0,108,108],
      "normalized_layout_bounds": null,
      "normalized_visual_bounds": null,
      "z_index": 0,
      "dependencies": [],
      "needs_context": true,
      "generation_method": "svg-native",
      "confidence": 0.9,
      "content": null,
      "font_size": null,
      "color": null,
      "font_weight": null
    }
  ]
}
