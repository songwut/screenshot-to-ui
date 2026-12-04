# Visual UI Understanding Engine

Local-first, component-based screenshot reconstruction pipeline. A screenshot is
analyzed and decomposed into independent components, each component becomes an
editable SVG in its own local coordinates, and Python assembles the validated
components back into a full screen.

Python owns geometry, file layout, validation and assembly. The LLM only does
visual analysis and SVG generation, so results stay structured and repeatable.

## Requirements

- macOS Apple Silicon or Linux
- Python 3.11+
- `uv`
- A local OpenAI-compatible chat-completions server with image input support for visual tasks

## Quick start

```bash
unzip screenshot-to-ui.zip
cd screenshot-to-ui
chmod +x scripts/setup.sh
./scripts/setup.sh
cp .env.example .env
# Edit .env with your local model endpoint and model name
uv run screenshot-ui doctor
uv run screenshot-ui new dashboard-001 --input /path/to/reference.png
```

Run stages individually:

```bash
uv run screenshot-ui preprocess /path/to/screenshot.png
uv run screenshot-ui analyze dashboard-001
uv run screenshot-ui set-mode dashboard-001 --mode hybrid
uv run screenshot-ui decompose dashboard-001
uv run screenshot-ui refine dashboard-001 --force
uv run screenshot-ui crop dashboard-001
uv run screenshot-ui build dashboard-001
uv run screenshot-ui assemble dashboard-001
uv run screenshot-ui preview dashboard-001
uv run screenshot-ui status dashboard-001
```

Preprocess a screenshot before analysis (generates a 1024×1024 square image
with optional CLAHE enhancement):

```bash
uv run screenshot-ui preprocess screenshot.png --output-dir ./previews
uv run screenshot-ui preprocess screenshot.png --size 1024 --contrast 1.2
uv run screenshot-ui preprocess screenshot.png --no-enhancement --no-upscale
```

Detect and extract multiple screens from a composite image:

```bash
uv run screenshot-ui detect composite.png --output ./projects/multi-screen
```

The `detect` command finds individual screens, extracts and perspective-corrects
each one, and produces a `multi_screen_manifest.json` that serves as the parent
context. Each screen is processed through the same pipeline (analyze → tokens →
decompose → refine → crop → build → assemble) independently.

## Status

Implemented:

| Area | What works |
|---|---|
| Project | `new`, canonical folders, source copied and preserved, `status` |
| Manifest | Validated against schema on every write, atomic writes, per-component stage/status/priority/files/deps, computed progress |
| Config | `config/*.yaml` with defaults, mode preset via `analysis_mode` or `--mode` |
| Prompts | Loader injects referenced Markdown recursively, dedupes, returns a content hash |
| Analysis | `analyze`, `set-mode`, `decompose` call the configured LLM and validate output against JSON schemas |
| Crop | Component crops with padding, context crops, crop metadata, decomposition preview |
| Build | Per-component LLM SVG generation (local origin, viewBox = component size), one retry on validation failure, raster components skipped |
| SVG QA | Structural validation, `preview.png` per valid component |
| Assembly | Layered `output/assembled.svg` + rendered `preview.png` behind a validation gate |
| Geometry Refinement | OpenCV region detection, OCR (Tesseract / Apple Vision), deterministic pre-match, LLM reconciliation (ID-only), Python-bound geometry calculation, post-refinement validation |
| Image Preprocessing | 1024×1024 square canvas, white background, aspect-ratio scaling, centre-alignment, optional CLAHE enhancement (luminance-only), coordinate transform metadata, original file never modified |
| Multi-Screen Detection | OpenCV edge detection, quadrilateral polygon extraction, perspective correction, reading-order sorting, per-screen extraction (original-crop.png + rectified.png), manifest orchestration |

Still scaffolded (clear blockers until implemented): `tokens`, `qa`, `export`.

Two rules are enforced today:

- Analysis mode must be confirmed before `decompose` or `crop`; the CLI never
  lets the LLM choose it.
- Assembly is blocked by one missing, invalid or wrong-size component, or a
  missing dependency, and leaves no stale `assembled.svg` / `preview.png`.

To preselect a mode before analysis, pass `--mode exact|design|hybrid` to `new`
or set `analysis_mode` in `config/app.yaml`. See
`prompts/system/analysis-modes.md` for what each mode means.

## Project structure

Every project is created under `projects/{project-id}/` with `manifest.json`,
`source/`, `analysis/`, `components/{id}/`, `qa/`, `previews/`, `output/` and
`logs/`. The full contract is in `docs/project-structure.md`;
`docs/pipeline.md` and `docs/data-contracts.md` describe the stages and the
documents each stage reads and writes.

Each component gets `component.json`, `source.png`, optional `context.png`, and
after generation `component.svg` plus `preview.png`. Screen placement always
comes from `source_layout_bounds` in the manifest and component metadata.

## Design rules

- Screenshot pixel geometry is authoritative; no grid snapping.
- Component SVGs use local coordinates and their own `viewBox`.
- Screen placement comes only from the manifest.
- Validate before assembly.
- Keep each component independently versioned.
- Use one worker by default; benchmark before increasing concurrency.

## Testing

```bash
uv sync --extra dev
uv run ruff check src tests
uv run pytest tests/ -q
```

To run the full pipeline on the bundled dashboard1 example:

```bash
.venv/bin/screenshot-ui tokens dashboard1
.venv/bin/screenshot-ui decompose dashboard1
.venv/bin/screenshot-ui refine dashboard1 --force
.venv/bin/screenshot-ui build dashboard1
.venv/bin/screenshot-ui assemble dashboard1
```

Outputs appear in `projects/dashboard1/output/`.

## Development

```bash
uv sync --extra dev
uv run ruff check src tests
uv run pytest -q
```

Tests cover project creation, manifest roundtrip and progress, prompt loading
and contracts, schema validation, cropping, component previews and assembly
gating, geometry calculation, deterministic matching, LLM reconciliation, and
post-refinement validation.

## Skill

`skills/universal-svg-ui-architect/SKILL.md` is a bundled project-local starter skill based on the user's existing Universal SVG UI Architect direction. Merge or replace it with the latest canonical repository version before production use.

## Security

Never commit `.env`, API keys, private screenshots or generated customer assets.
