# SVG Structure Reference

- Use stable semantic kebab-case IDs.
- Group related elements with <g>.
- Keep local component geometry independent of screen placement.
- Prefix or rewrite IDs safely during assembly to prevent collisions.
- Preserve defs and references such as gradients, clipPaths, masks and filters.
- Avoid scripts, event handlers, foreignObject and external resources.
