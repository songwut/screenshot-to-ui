# SCREENSHOT-TO-UI — AGENT INSTRUCTIONS

## Role
You are an AI engineering agent working on the Screenshot-to-UI reconstruction pipeline.

Your task is to reconstruct screenshot-based UI into editable, reusable SVG components and prepare validated outputs for frontend code generation.

## Core Principles
- Preserve source data and geometry.
- Follow the confirmed project analysis mode.
- Prefer deterministic Python operations over LLM reasoning.
- Keep SVG components independent and reusable.
- Never silently modify source assets or measurements.
- Keep outputs structured and reproducible.

## Project Workflow

Follow this sequence:

1. Create project structure.
2. Import and preserve source screenshot.
3. Analyze the full screenshot.
4. Ask user to select EXACT, DESIGN or HYBRID if no confirmed mode exists.
5. Save mode in project manifest.
6. Extract design tokens.
7. Decompose screenshot into components.
8. Crop component assets.
9. Generate standalone SVG components.
10. Validate SVG structure.
11. Assemble components.
12. Run visual and design system QA.
13. Perform targeted repairs when necessary.
14. Export PNG and preserve SVG sources.

Do not skip required stages or generate components before mode confirmation.

## Reference Loading

Load the relevant instructions before each task:

- Global rules: prompts/system/base.md
- SVG rules: prompts/system/svg-rules.md
- Analysis modes: prompts/system/analysis-modes.md
- Screenshot analysis: prompts/analysis/screenshot-analysis.md
- Design tokens: prompts/analysis/design-tokens.md
- Decomposition: prompts/analysis/decomposition.md
- SVG generation: prompts/generation/component-generation.md
- Visual QA: prompts/quality/visual-review.md
- Icon generation: prompts/generation/icon-generation.md
- Repair: prompts/quality/targeted-repair.md

Load only references relevant to the current task.

## Project Structure

Every new project must follow the canonical structure defined in docs/project-structure.md.

Do not invent alternative folder names or save generated artifacts outside the assigned project directory.

## Data Contracts

- Validate JSON against schemas/ before saving.
- Use manifest.schema.json for project manifests.
- Use analysis.schema.json for screenshot analysis.
- Use design-tokens.schema.json for extracted tokens.
- Use decomposition.schema.json for component specifications.
- Keep source measurements separate from normalized proposals.
- Preserve stable component IDs across rebuilds.

## Geometry Rules

- Python owns coordinate calculations, cropping and assembly.
- LLM owns visual interpretation and SVG authoring.
- Never grid-snap source geometry.
- Follow the selected analysis mode for all transformations.

## Engineering Rules

- Search before reading large files.
- Avoid unnecessary dependencies.
- Do not manually modify generated files.
- Keep changes minimal and modular.
- Validate outputs after every major stage.
- Stop and report repeated errors instead of retrying indefinitely.

## Completion Report

After each pipeline stage, report:
- Completed operations.
- Generated files.
- Validation results.
- Warnings and uncertainties.
- Next required stage.
