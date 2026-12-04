# Architecture

Python orchestrates deterministic stages. LLMs perform visual reasoning and
SVG generation. JSON manifests are authoritative for geometry and component
placement.

Core flow (as implemented in this repository):

```
Import (new) → Analyze → Decompose → Crop → Build (generate)
             → Validate → Assemble → Render (preview)
```

Later phases add design-token generation (normalize), Visual QA + Targeted
Repair, and Export. Unlimited-SVG is intentionally excluded from the MVP and
may later be added as an optional art-vectorization engine for special
illustrations and decorative graphics.

## Module map (spec name → actual path)

| Spec name | Actual path | Notes |
| --- | --- | --- |
| project manifest | `src/screenshot_to_ui/core/manifest.py` | `ProjectManifest`, stage recording, atomic writes |
| shared data models | `src/screenshot_to_ui/core/models.py` | `Bounds`, `ComponentSpec`, `Decomposition` |
| decomposition | `src/screenshot_to_ui/core/decomposition.py` | load/validate the analysis document |
| project lifecycle | `src/screenshot_to_ui/core/project.py` | `create_project`, canonical paths |
| event tracking | `src/screenshot_to_ui/core/tracker.py` | `logs/events.jsonl`, `logs/prompts.jsonl` |
| config | `src/screenshot_to_ui/config/loader.py` | YAML over built-in defaults |
| LLM client | `src/screenshot_to_ui/engines/llm_client.py` | OpenAI-compatible, vision, `probe()` |
| prompt engine | `src/screenshot_to_ui/engines/prompts.py` | reference resolution, hashing, context injection |
| crop | `src/screenshot_to_ui/imaging/cropper.py` | Pillow, per-component `source.png` |
| decomposition preview | `src/screenshot_to_ui/imaging/preview.py` | boxes + ids over the source image |
| SVG validator | `src/screenshot_to_ui/svg/validator.py` | defusedxml, viewBox/size checks |
| assembler | `src/screenshot_to_ui/svg/assembler.py` | placement, z-order, id namespacing |
| renderer | `src/screenshot_to_ui/svg/renderer.py` | resvg-py PNG rendering |
| SVG preview | `src/screenshot_to_ui/svg/preview.py` | per-component and project previews |
| JSON validation | `src/screenshot_to_ui/validators/json_validator.py` | schema validation + `extract_json` |
| CLI | `src/screenshot_to_ui/cli.py` | Typer app, one command per pipeline stage |

Prompts live in `prompts/` (`system/`, `analysis/`, `generation/`,
`quality/`) and JSON schemas in `schemas/`; both are read from disk at
runtime and covered by contract tests.
