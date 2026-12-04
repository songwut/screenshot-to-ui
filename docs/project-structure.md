# Project Structure

- manifest.json — Project metadata, analysis mode, source image และสถานะ Pipeline
- component.json — Component ID, bounds, parent, dependencies และ generation status
- component.svg — SVG ต้นฉบับของ Component
- preview.png — ภาพ Render จาก SVG
- visual-report.json — ผลตรวจความเหมือนต้นฉบับ
- design-system-report.json — ผลตรวจ Spacing, Grid และ Design Tokens


projects/{project-id}/
│
├── manifest.json
│
├── source/
│   └── original.png
│
├── analysis/
│   ├── screenshot-analysis.json
│   ├── design-tokens.json
│   └── decomposition.json
│
├── components/
│   ├── card-001/
│   │   ├── component.json
│   │   ├── source.png
│   │   ├── component.svg
│   │   └── preview.png
│   └── ...
│
├── assets/
│
├── qa/
│   ├── visual-report.json
│   └── design-system-report.json
│
└── output/
    ├── assembled.svg
    ├── preview.png
    └── exports/
