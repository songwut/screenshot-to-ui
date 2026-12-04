# TASK: REVIEW COMPONENT

Compare generated SVG preview with the supplied crop.

Check silhouette, geometry, text, alignment, colors, borders, radii, shadows, layer order and editability.

Do not regenerate immediately. Identify specific mismatches with local bounds and severity.

Return valid JSON only:
{
  "component_id": "",
  "score": 0,
  "issues": [
    {
      "type": "",
      "severity": "critical|major|minor",
      "description": "",
      "local_bounds": [0,0,10,10],
      "suggested_fix": ""
    }
  ],
  "approved": false
}
