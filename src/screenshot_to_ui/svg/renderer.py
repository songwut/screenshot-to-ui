from pathlib import Path


def render_svg(
    svg_path: Path,
    output_path: Path,
    width: int | None = None,
    height: int | None = None,
):
    try:
        import resvg_py
    except ImportError as exc:
        raise RuntimeError("Install project dependencies: uv sync") from exc

    svg_text = svg_path.read_text(encoding="utf-8")
    kwargs = {"svg_string": svg_text}
    if width is not None:
        kwargs["width"] = width
    if height is not None:
        kwargs["height"] = height

    png_bytes = resvg_py.svg_to_bytes(**kwargs)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(png_bytes)
    return output_path
