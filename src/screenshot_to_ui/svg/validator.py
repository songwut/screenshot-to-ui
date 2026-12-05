from pathlib import Path

from defusedxml import ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"


def validate_svg(path: Path, expected_size: tuple[int, int] | None = None) -> dict:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        return {"valid": False, "errors": [f"XML parse failed: {exc}"]}

    errors = []
    if root.tag != f"{{{SVG_NS}}}svg":
        errors.append("Root element is not SVG namespace")
    if "viewBox" not in root.attrib:
        errors.append("Missing viewBox")
    if "width" not in root.attrib or "height" not in root.attrib:
        errors.append("Missing width or height")

    ids = []
    for element in root.iter():
        if "id" in element.attrib:
            ids.append(element.attrib["id"])
        if element.tag.endswith("script"):
            errors.append("Script element is not allowed")
        if element.tag.endswith("foreignObject"):
            errors.append("foreignObject is not allowed")
        for key, value in element.attrib.items():
            if key.lower().startswith("on"):
                errors.append(f"Event-handler attribute is not allowed: {key}")
            if (
                key in {"href", "{http://www.w3.org/1999/xlink}href"}
                and value
                and not value.startswith("#")
                and not value.startswith("data:")
            ):
                errors.append("External href is not allowed")

    if len(ids) != len(set(ids)):
        errors.append("Duplicate SVG IDs")

    if expected_size:
        expected_width, expected_height = expected_size
        try:
            parts = [float(v) for v in root.attrib["viewBox"].replace(",", " ").split()]
            if len(parts) != 4 or parts != [
                0.0,
                0.0,
                float(expected_width),
                float(expected_height),
            ]:
                errors.append(
                    "viewBox does not match expected local component dimensions"
                )
        except (ValueError, KeyError):
            errors.append("Invalid viewBox")

    return {
        "valid": not errors,
        "errors": errors,
        "viewBox": root.attrib.get("viewBox"),
    }
