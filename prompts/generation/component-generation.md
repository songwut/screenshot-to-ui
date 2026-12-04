# TASK: RECONSTRUCT ONE SVG COMPONENT

Reconstruct only the assigned component from its crop and optional context image.

## Inputs

- Confirmed analysis_mode.
- Component specification.
- Original component crop.
- Optional context crop.
- Source design tokens.
- Normalized design tokens, when applicable.
- OCR text.
- Parent information.

## Mode Policy
Follow `prompts/system/analysis-modes.md`.
The confirmed project analysis_mode is authoritative.
Do not redefine or override mode rules here.

## Geometry

- Local origin is (0,0).
- viewBox must exactly match the assigned component width and height.
- If the component renders visual content beyond its layout box (drawn shadow, glow, focus ring), the assigned width and height are that rendered visual size. Place the main object centered in the viewBox, with the visual effects extending to its edges.
- Do not include the component's screen-level x/y position; screen placement belongs to the assembly engine.
- Do not use padded crop dimensions as the component viewBox.
- Preserve measured proportions and pixel geometry in EXACT and HYBRID.
- DESIGN uses normalized geometry when supplied.
- Do not fill unused space or silently alter component bounds.
- Document visual overflow.

## SVG Requirements

- Standalone SVG.
- Explicit SVG namespace, width, height and viewBox.
- Semantic stable IDs and logical groups.
- Editable text whenever possible.
- Prefer simple primitives; use paths only when needed.
- No foreignObject, scripts, event handlers or external dependencies.
- Do not embed the screenshot.
- Preserve required catalog IDs.
- Do not duplicate elements that belong to a parent or sibling component.
- Do not add backgrounds, margins or padding that are not visible in the crop.
- Reconstruct only the assigned component; never generate the whole screen.

## Text

- Preserve supplied OCR text exactly.
- Do not silently correct spelling or invent missing text.
- Record font uncertainty.
- Use source typography in EXACT and HYBRID.
- Use normalized typography in DESIGN when supplied.

## Output

Return complete SVG only.
No Markdown fences or explanation.
