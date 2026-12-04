# Data contracts

Every pipeline document has a JSON schema in `schemas/` and a canonical path
inside the project directory. Paths below are relative to
`projects/<name>/` unless noted.

## manifest.json (project root)

`schemas/manifest.schema.json` — the source of truth for project state.

- `analysis_mode`: `EXACT` | `DESIGN` | `HYBRID` (or `null` until confirmed)
- `mode_confirmed`: set by `set-mode`; gates later LLM stages
- `source_image`: filename of the screenshot in `source/`
- `canvas`: `{width, height}` in source pixels
- `components`: one entry per component with `id`, `status`, `stage`,
  `priority`, `files`, `depends_on`
- `stages`: per-stage timestamps and statuses
- `created_at`, `updated_at`: ISO 8601 UTC

`record_stage(project, stage, status, **details)` and `upsert_component`
in `src/screenshot_to_ui/core/manifest.py` are the only writers; the
manifest is schema-validated and written atomically
(`manifest.json.tmp` + `os.replace`).

## analysis/screenshot-analysis.json

`schemas/analysis.schema.json` — LLM visual analysis of the full screenshot.

- `canvas`: `{width, height}` (must match the actual image size)
- `layout_type`, `background`: short descriptions
- `regions`: `{id, type, layout_bounds: [x, y, width, height]}`
- `typography`, `colors`, `observations`, `uncertainties`

## analysis/decomposition.json

`schemas/decomposition.schema.json` — the component tree. Each component
requires 12 fields: `id`, `name`, `type`, `source_layout_bounds`,
`source_visual_bounds`, `source_crop_bounds`, `parent_id`, `children`,
`z_index`, `dependencies`, `needs_context`, `generation_method` (plus
optional `confidence`, `mode_override`, normalized bounds).

The typed models in `src/screenshot_to_ui/core/models.py`
(`ComponentSpec`, `Decomposition`) accept bounds in array or object form;
`src/screenshot_to_ui/core/decomposition.py` provides
`load_decomposition(project_dir)` and `validate_decomposition(document)`.

Bounds are source-image pixel rectangles `[x, y, width, height]`:

- `source_layout_bounds`: the component's slot in the layout (its position)
- `source_visual_bounds`: the visual element (may differ from the slot)
- `source_crop_bounds`: the actual crop region, including padding

## components/<id>/

Written by `crop` and `build`:

- `component.json`: the decomposition entry plus crop metadata
  (`crop_width`, `crop_height`, `source_origin`,
  `component_origin_in_crop`, `component_size`)
- `source.png`: the padded crop of the source screenshot
- `component.svg`: generated SVG — **local origin, viewBox equals the
  component size** (`source_layout_bounds[2:4]`); never screen coordinates
- `preview.png`: rendered by `validate`/`preview` for eyeballing

## output/ and qa/

- `output/preview.svg`: assembled screen (components translated to
  `source_layout_bounds` positions, z-ordered, ids namespaced
  `<component>__<id>`)
- `output/preview.png`: resvg render at canvas size
- `qa/assembly-report.json`: per-component placement + errors
- `qa/validation.json`: per-component SVG validation results

## logs/

- `events.jsonl`: stage transitions and events (mode confirmed, etc.)
- `prompts.jsonl`: one line per LLM call with the prompt content hash,
  used for reproducibility
