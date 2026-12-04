# Screenshot-to-UI

Local-first, component-based screenshot reconstruction scaffold.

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
uv run screenshot-ui analyze dashboard-001
uv run screenshot-ui decompose dashboard-001
uv run screenshot-ui crop dashboard-001
uv run screenshot-ui status dashboard-001
```

The scaffold deliberately stops before pretending that unimplemented LLM stages work. `analyze` and `decompose` call the configured model; generation, assembly and visual QA are staged for implementation and report clear blockers until enabled.

## Design rules
- Screenshot pixel geometry is authoritative; no grid snapping.
- Component SVGs use local coordinates and their own `viewBox`.
- Screen placement comes only from the manifest.
- Validate before assembly.
- Keep each component independently versioned.
- Use one worker by default; benchmark before increasing concurrency.

## Skill
`skills/universal-svg-ui-architect/SKILL.md` is a bundled project-local starter skill based on the user's existing Universal SVG UI Architect direction. Merge or replace it with the latest canonical repository version before production use.

## Security
Never commit `.env`, API keys, private screenshots or generated customer assets.
