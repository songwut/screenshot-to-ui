# Geometry Reference

- Source screenshot coordinates use top-left origin.
- Bounds format: [x, y, width, height].
- Component SVG uses local origin (0,0).
- Screen-level placement belongs to the manifest and assembler.
- Do not grid-snap measured screenshot geometry.
- Keep layout_bounds, visual_bounds and crop_bounds distinct.
- Padding added to a crop must not change the component viewBox.
