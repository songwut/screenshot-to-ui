# Workflow

1. Import source screenshot.
2. Analyze full screenshot once.
3. Extract design tokens.
4. Decompose into components.
5. Crop component and optional context images.
6. OCR text.
7. Generate each component independently.
8. Validate SVG.
9. Normalize structure without visual changes.
10. Assemble using manifest coordinates.
11. Render preview.
12. Compare with source and generate QA report.
13. Repair only failing components.
14. Export PNG and retain SVG sources.
