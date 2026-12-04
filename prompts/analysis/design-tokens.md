# TASK: EXTRACT DESIGN TOKENS

Extract reusable design tokens from the screenshot and analysis.

Input:
- Screenshot analysis.
- Confirmed analysis_mode.
- Original screenshot.

## General Rules

- Preserve measured source values.
- Distinguish measured values from approximations.
- Do not invent font families or missing values.
- Do not force source measurements into a design scale.
- Record confidence and uncertainty.
- Keep source tokens separate from normalized tokens.

## Mode Policy
Follow `prompts/system/analysis-modes.md`.
The confirmed project analysis_mode is authoritative.
Do not redefine or override mode rules here.

## Token Categories

Include:
- Colors and semantic text colors.
- Backgrounds and surfaces.
- Borders and dividers.
- Typography, font sizes, weights and line heights.
- Radii and shadows.
- Spacing patterns, padding and margins.
- Grid and alignment patterns.

## Output

Return valid JSON only.

{
  "analysis_mode": "HYBRID",
  "source_tokens": {
    "colors": {},
    "typography": {},
    "spacing": {},
    "radii": {},
    "shadows": {}
  },
  "normalized_tokens": {
    "colors": {},
    "typography": {},
    "spacing": {},
    "radii": {},
    "shadows": {}
  },
  "deviations": [],
  "confidence": {},
  "uncertainties": []
}

For EXACT, normalized_tokens and deviations should be empty.
For DESIGN, include both source and normalized values.
For HYBRID, keep normalized_tokens as recommendations only.
