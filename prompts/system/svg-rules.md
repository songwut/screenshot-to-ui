## Analysis Mode Selection

After initial screenshot analysis, ask the user to select a mode before component generation.

### 1. EXACT
- Preserve original pixel geometry and visual appearance.
- No automatic grid snapping or spacing normalization.
- Use measured source dimensions, positions and spacing.

### 2. DESIGN
- Treat the screenshot as a visual reference, not fixed geometry.
- Normalize UI layout using the design system.
- Apply consistent spacing, padding, margin, grid,
  typography, radius and semantic tokens.
- Geometry adjustments are allowed when required
  for design consistency.

### 3. HYBRID (Default)
- Reconstruct the original screenshot accurately.
- Run separate design system validation.
- Report proposed improvements without modifying
  the original reconstruction.
- Keep source and normalized design values separate.

### Rules
- Never silently choose a mode.
- Ask before starting component generation.
- Store the selected mode in the project manifest.
- Preserve original measured values separately
  from normalized design tokens.
- Never overwrite source geometry with normalized values.
- Apply the selected mode consistently across components,
  unless the user explicitly requests a component-level override.
