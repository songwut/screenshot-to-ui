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
- Include z_index, dependencies, needs_context and generation_method.
- Do not generate SVG.
- Preserve component identity across rebuilds.

## Mode Policy
Follow `prompts/system/analysis-modes.md`.
The confirmed project analysis_mode is authoritative.
Do not redefine or override mode rules here.

## Geometry Fields

- source_layout_bounds
- source_visual_bounds
- source_crop_bounds
- normalized_layout_bounds (optional)
- normalized_visual_bounds (optional)

All bounds use [x,y,width,height].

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
      "confidence": 0.9
    }
  ]
}
