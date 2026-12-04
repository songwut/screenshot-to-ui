# ANALYSIS MODES

This file is the single source of truth for EXACT, DESIGN and HYBRID modes.

All pipeline stages must follow the confirmed project analysis mode.

## EXACT
- Preserve original pixel geometry and visual appearance.
- No grid snapping or spacing normalization.
- Use source measurements and source design tokens.

## DESIGN
- Treat screenshot as a visual reference.
- Normalize layout using a consistent design system.
- Apply spacing, padding, margin, grid, typography, radii and semantic tokens.
- Geometry adjustments are allowed.
- Preserve source measurements for traceability.

## HYBRID
- Reconstruct the original screenshot accurately.
- Run separate design system validation.
- Keep source and normalized values separate.
- Report proposed improvements without modifying source geometry.

## Global Rules
- Never silently choose a mode.
- Ask the user before component decomposition if no confirmed mode exists.
- Reuse an existing confirmed project mode.
- Store the selected mode in the project manifest.
- Never overwrite source measurements with normalized values.
- Component-level overrides require explicit user approval.
