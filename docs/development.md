# Development

## Setup

```sh
uv sync            # or: pip install -e .
cp .env.example .env   # set LLM_BASE_URL, LLM_MODEL, LLM_API_KEY
.venv/bin/python -m screenshot_to_ui doctor
```

`doctor` checks config files, schemas, prompts, the LLM endpoint and the
resvg renderer. `doctor --probe` additionally pings
`GET {LLM_BASE_URL}/models`.

Environment variables (`.env` or environment):

| Variable | Default | Purpose |
| --- | --- | --- |
| `LLM_BASE_URL` | required | OpenAI-compatible base URL (ends in `/v1`) |
| `LLM_API_KEY` | `local` | Bearer token |
| `LLM_MODEL` | required | Model id, must be vision-capable |
| `LLM_TIMEOUT` | `300` | Per-request timeout seconds |
| `LLM_REASONING_EFFORT` | unset | low/medium/xhigh, forwarded to the model |

## Running the pipeline

```sh
screenshot-ui new dashboard1 --input /path/to/shot.webp
screenshot-ui set-mode dashboard1 --mode HYBRID
screenshot-ui analyze dashboard1
screenshot-ui decompose dashboard1
screenshot-ui crop dashboard1
screenshot-ui build dashboard1
screenshot-ui validate dashboard1
screenshot-ui assemble dashboard1
screenshot-ui preview dashboard1
screenshot-ui status dashboard1
screenshot-ui doctor --probe
```

Real runs on a local model: set `LLM_REASONING_EFFORT=medium` for
speed on reasoning models (e.g. `mlx-community/Qwen3.8-27B-4bit` on
Splash at `http://127.0.0.1:8000/v1`).

## Tests

```sh
.venv/bin/ruff check src tests
.venv/bin/python -m pytest -q
```

Contract tests (`tests/test_llm_contract.py`) stand up a stub
OpenAI-compatible HTTP server in a thread and assert the exact request
shape the client sends (model, temperature, `reasoning_effort`,
`response_format`), JSON recovery, and prompt composition. No network or
real model is needed.

Docs are covered by `tests/test_docs_contract.py`, which asserts that
documents, schemas, prompts and CLI commands referenced in the docs exist.

## Layout

```
src/screenshot_to_ui/
  cli.py                Typer app: the whole pipeline surface
  config/loader.py      YAML config over built-in defaults
  core/
    project.py          create_project / paths
    manifest.py         ProjectManifest + schema-validated writes
    models.py           Bounds / ComponentSpec / Decomposition
    decomposition.py    load / validate the analysis document
    tracker.py          logs/, events.jsonl, prompts.jsonl
  engines/
    llm_client.py       OpenAI-compatible client (+ probe)
    prompts.py          prompt assembly, references, hashing
  imaging/              cropper, decomposition preview (Pillow)
  svg/                  validator, assembler, renderer, preview
  validators/           JSON schema validation + extract_json
prompts/                system/ analysis/ generation/ quality/
schemas/                JSON schemas for every pipeline document
config/                 app.yaml, pipeline.yaml, models.yaml, quality.yaml
projects/               one directory per project (gitignored)
```
