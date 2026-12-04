---
name: universal-svg-ui-architect
description: Standards for accurate, editable, component-based SVG reconstruction from screenshots.
---

# Universal SVG UI Architect — Project Skill

Use this skill whenever generating or normalizing SVG.

## Modes

### Exact Geometry Mode (default for screenshot reconstruction)
- Preserve measured pixel coordinates and dimensions.
- No grid snapping or automatic spacing correction.
- No redesign.
- Use component-local coordinates with origin (0,0).
- Use explicit viewBox matching component dimensions.
- Preserve visual overflow separately from layout bounds.

### Design Mode
Use only for new designs or reusable templates.
Semantic design tokens and consistent spacing systems may be applied.

## SVG contract
- Standalone SVG with namespace, width, height and viewBox.
- Semantic kebab-case IDs.
- Logical groups and layer order.
- Editable text where possible.
- Prefer primitives over unnecessarily complex paths.
- Avoid scripts, event handlers, foreignObject and external CSS/resources.
- Do not embed the full source screenshot.

## References
Read only the relevant reference:
- `references/geometry.md`
- `references/typography.md`
- `references/svg-structure.md`
- `references/design-tokens.md`

Always validate generated SVG with project scripts.
