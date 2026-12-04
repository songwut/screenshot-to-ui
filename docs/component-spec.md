# Component Specification

Each component has:
- stable ID
- semantic name and type
- parent and child relationships
- layout_bounds: visible layout footprint
- visual_bounds: includes shadow/overflow
- crop_bounds: crop source rectangle
- z_index
- dependencies
- generation_method
- confidence/uncertainties

Component SVG uses local origin (0,0); screen placement is stored only in layout manifest.
