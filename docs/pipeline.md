# Pipeline

The pipeline turns one screenshot into a componentized UI: per-component
editable SVGs, assembled into a single screen-sized SVG, rendered to PNG,
with QA reports at every gate.

## Stages

| Stage | CLI command | Input | Output | Engine |
| --- | --- | --- | --- | --- |
| Project setup | `new` | source image | `projects/<name>/` + `manifest.json` | deterministic |
| Mode confirmation | `set-mode` | manifest | `manifest.analysis_mode` + `mode_confirmed` | deterministic |
| Screenshot analysis | `analyze` | source image | `analysis/screenshot-analysis.json` | LLM (vision) |
| Decomposition | `decompose` | source + analysis | `analysis/decomposition.json` | LLM (vision) |
| Cropping | `crop` | source + decomposition | `components/<id>/source.png` + `previews/decomposition.png` | deterministic (Pillow) |
| SVG generation | `build` | component crop + spec | `components/<id>/component.svg` | LLM (vision) |
| Validation | `validate` | component SVGs | `qa/validation.json` + `components/<id>/preview.png` | deterministic (defusedxml + resvg) |
| Assembly | `assemble` | component SVGs + manifest | `output/preview.svg` + `output/preview.png` + `qa/assembly-report.json` | deterministic |

`tokens`, `qa` and `export` are later phases and are not yet implemented
(they exit with a message instead of running).

## Deterministic vs LLM

Deterministic stages never call the LLM: project creation, mode policy,
cropping, validation, assembly and rendering. LLM stages are always
schema-constrained (`response_format: json_schema`, `strict: true`) and the
raw model output is always saved beside the parsed document
(`analysis/*.raw.txt`) so a failed validation can be inspected.

## Modes

The confirmed `analysis_mode` (EXACT, DESIGN or HYBRID) gates the pipeline:

- `decompose` refuses to run until `mode_confirmed` is true in the manifest.
- If the model returns a different `analysis_mode` in the decomposition
  output, the stage fails instead of overwriting the project mode.
- The mode is injected into every LLM prompt and defines the fidelity
  contract (see `prompts/system/analysis-modes.md`).

## Failure behavior

- JSON extraction failure: raw output kept, stage logged `failed`, CLI exits
  with the error list and the raw file path.
- Schema validation failure: same, with the per-property error list.
- Assembly failure (missing dependency, invalid SVG, missing component.svg):
  per-component errors are recorded in `qa/assembly-report.json`; the stage
  fails with the combined error text.
