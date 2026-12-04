# Component Specification

Each component has:
- stable ID
- semantic name and type
- parent and child relationships
- layout_bounds: visible layout footprint
- visual_bounds: includes shadow/overflow
- crop_bounds: crop source rectangle
- crop metadata: source origin, origin inside crop, crop size, padding
- z_index
- dependencies
- generation_method
- confidence/uncertainties

## Production status

Each component in `manifest.json` tracks:

- `status`: pending | in_progress | completed | failed | needs_revision
- `stage`: pending | analyzing | cropping | cropped | generating | validating | qa_review | completed | failed | needs_revision
- `priority`, `files`, `depends_on`, `version`

The manifest computes `progress` (total/completed/failed/pending) on every save.
`pending` means remaining work, so it includes in-progress components.

Component SVG uses local origin (0,0); screen placement is stored only in layout manifest.

