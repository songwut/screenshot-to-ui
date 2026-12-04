# TASK: SCREEN-LEVEL VISUAL QA

Compare assembled preview with original screenshot and supplied difference image.

Inspect global alignment, missing components, dimensions, overlaps, typography, colors, background, hierarchy, clipping and overflow.

Do not request regeneration of components that already match.

Return valid JSON only:
{
  "screen_score": 0,
  "issues": [
    {
      "component_id": "",
      "type": "",
      "severity": "critical|major|minor",
      "description": "",
      "recommended_action": "repair-component|repair-layout|manual-review"
    }
  ],
  "passed": false
}
