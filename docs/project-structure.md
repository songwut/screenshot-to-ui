# Project Structure

Every project created by the pipeline must follow this canonical structure.
Python creates it; agents must not invent alternative folder names or save
artifacts outside the assigned project directory.

```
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
│   │   ├── context.png
│   │   ├── component.svg
│   │   ├── preview.png
│   │   └── history/
│   └── header-001/
│       └── ...
│
├── assets/
│
├── qa/
│   ├── visual-report.json
│   ├── design-system-report.json
│   └── comparisons/
│
├── previews/
│   └── decomposition.png
│
├── output/
│   ├── assembled.svg
│   ├── preview.png
│   └── exports/
│       ├── screen-1x.png
│       ├── screen-2x.png
│       └── screen-3x.png
│
└── logs/
    ├── pipeline.jsonl
    └── events.jsonl
```

## File responsibilities

| Path | Responsibility |
|---|---|
| `manifest.json` | Project metadata, analysis mode, source image, pipeline status. Source of truth for project configuration. |
| `source/original.png` | Original screenshot, preserved without modification. |
| `analysis/screenshot-analysis.json` | Full screenshot analysis output. |
| `analysis/design-tokens.json` | Source tokens and separate normalized design tokens. |
| `analysis/decomposition.json` | Component hierarchy and source geometry. |
| `components/{id}/component.json` | Component ID, bounds, parent, dependencies, files, status. |
| `components/{id}/source.png` | Cropped component image used for generation. |
| `components/{id}/context.png` | Wider context crop when the component needs neighbours. |
| `components/{id}/component.svg` | Canonical editable SVG source (component-local coordinates). |
| `components/{id}/preview.png` | Render of the component SVG. |
| `qa/visual-report.json` | Visual fidelity QA results. |
| `qa/design-system-report.json` | Design system consistency report. |
| `previews/decomposition.png` | Source screenshot with every component box and id drawn by Python, for checking decomposition before generation. |
| `output/assembled.svg` | Complete assembled screen. |
| `output/preview.png` | Full-screen rendered preview. |
| `output/exports/*.png` | PNG exports at 1x, 2x and 3x. |
| `logs/pipeline.jsonl` | Stage execution history. |
| `logs/events.jsonl` | Project event history. |

## Manifest is not the decomposition manifest

- `manifest.json` (this file) holds project configuration and state.
- `analysis/decomposition.json` holds the component tree and geometry.
- `src/screenshot_to_ui/core/manifest.py` is the code that reads, writes and
  validates `manifest.json`.

Do not mix these three responsibilities.

## Geometry separation

- `source_layout_bounds` — logical layout area.
- `source_visual_bounds` — visible area including overflow.
- `source_crop_bounds` — image crop region (may include padding).
- `normalized_*_bounds` — proposals only; never overwrite source values.

Crop padding must never change a component's SVG `viewBox`.

## Assembly contract

- Python places components; the LLM never sets screen coordinates.
- Each `component.svg` root `viewBox` must equal its `source_layout_bounds`
  width and height, and `output/assembled.svg` translates it to that bounds'
  `x`/`y`.
- Components are layered by `z_index`, then manifest `priority`.
- Every SVG id is prefixed with the component id, and internal `url(#id)` /
  `href="#id"` references are rewritten, so ids cannot collide.
- Assembly is gated: a missing, unparseable, invalid or wrong-size component,
  or a missing dependency, blocks assembly. No stale `assembled.svg` or
  `preview.png` is kept in that case; the reason is written to
  `qa/assembly-report.json`.
- Successful assembly marks every component `completed` and renders
  `output/preview.png` from the assembled SVG.
