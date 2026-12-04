# TASK: SCREENSHOT ANALYSIS

Analyze the full screenshot. Do not generate SVG.

## Objectives

Identify:
- Canvas dimensions and layout regions.
- Visual hierarchy and component relationships.
- Typography, colors, backgrounds, borders, shadows and radii.
- Icons, assets and visible text.
- Layout alignment, spacing and responsive clues.

## Geometry

- Origin is top-left (0,0).
- Bounds are [x, y, width, height] in source pixels.
- Do not grid-snap or normalize geometry during initial analysis.
- Distinguish layout_bounds from visual_bounds.
- Record crop_bounds separately when applicable.
- Record uncertainty rather than inventing measurements.
- Preserve original measured values.

## Analysis Mode Selection

Mode definitions and global rules: `prompts/system/analysis-modes.md`.

After completing initial analysis, ask the user to select a mode BEFORE component decomposition or generation.

Available modes:

1. EXACT
   - Preserve original pixel geometry and visual appearance.
   - No grid snapping or spacing normalization.

2. DESIGN
   - Treat screenshot as a visual reference.
   - Normalize layout using a consistent design system.
   - Apply consistent spacing, padding, margin, grid,
     typography, radii and semantic tokens.
   - Geometry adjustments are allowed.

3. HYBRID (Default)
   - Preserve original geometry for reconstruction.
   - Perform separate design system validation.
   - Report proposed improvements without modifying source geometry.

Rules:
- Never silently choose a mode.
- Ask the user and wait for confirmation.
- Do not proceed to component decomposition until confirmed.
- Store the selected mode in project manifest.
- If a confirmed project mode already exists, reuse it.
- Do not ask again unless the user requests a mode change.

## Output

Return valid JSON only for the initial analysis.
Do not include mode selection inside the JSON as an assumed user choice.

{
  "canvas": {
    "width": 0,
    "height": 0
  },
  "layout_type": "",
  "background": "",
  "regions": [],
  "typography": [],
  "colors": [],
  "observations": [],
  "uncertainties": []
}
