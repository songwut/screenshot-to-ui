# QUALITY — Design System Review

Evaluate the reconstructed output against the design system contract.

This review is separate from visual fidelity QA. Do not merge the two into a
single score.

## What to evaluate

- Spacing consistency.
- Padding consistency.
- Margin consistency.
- Grid alignment.
- Typography scale, weights and line heights.
- Radius consistency.
- Color semantics.
- Component consistency.
- Reusable design tokens.

## Mode behavior

### EXACT
- Report deviations only.
- Never normalize automatically.
- Source geometry and tokens remain authoritative.

### DESIGN
- Validate against the approved normalized design system.
- Report where the output deviates from approved normalized values.

### HYBRID
- Compare source measurements with normalized recommendations.
- Report suggested improvements.
- Never modify the source reconstruction.

## Output

Return JSON matching `schemas/qa-report.json`'s `design_system` section:

```json
{
  "status": "pass | warning | fail",
  "issues": [
    {
      "type": "spacing_inconsistency",
      "component_id": "card-001",
      "source_value": 13,
      "recommended_value": 16,
      "confidence": 0.92
    }
  ]
}
```

Use measured values only. Report uncertainty instead of inventing numbers.
