"""Deterministic screen assembly.

Python owns geometry: every component SVG is generated in local coordinates,
then translated to its source layout position and layered by ``z_index``.
Assembly is gated on SVG validation: one invalid component blocks the screen.
"""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as StdET

from defusedxml import ElementTree as ET

from screenshot_to_ui.core.manifest import (
    load_project_manifest,
    record_stage,
    upsert_component,
)
from screenshot_to_ui.svg.renderer import render_svg
from screenshot_to_ui.svg.validator import SVG_NS, validate_svg

StdET.register_namespace("", SVG_NS)


class AssemblyError(RuntimeError):
    """Raised when the assembly gate rejects one or more components."""

    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _read_component(component_dir: Path) -> dict:
    metadata_file = component_dir / "component.json"
    if not metadata_file.is_file():
        raise FileNotFoundError(metadata_file)
    return json.loads(metadata_file.read_text(encoding="utf-8"))


def _collect(project: Path) -> list[dict]:
    """Read component metadata in manifest priority order."""
    manifest = load_project_manifest(project)
    priorities = {component.id: component.priority for component in manifest.components}
    placements = []
    for component_dir in sorted((project / "components").iterdir()):
        if not component_dir.is_dir():
            continue
        try:
            component = _read_component(component_dir)
        except FileNotFoundError:
            continue
        component["_dir"] = component_dir
        component["_priority"] = priorities.get(component["id"], 0)
        placements.append(component)
    placements.sort(key=lambda c: (c.get("z_index", 0), c["_priority"], c["id"]))
    return placements


def _prefix_ids(root, component_id: str) -> None:
    """Namespace every SVG id so components cannot collide after assembly."""
    mapping = {}
    for element in root.iter():
        identifier = element.attrib.get("id")
        if identifier:
            new_id = f"{component_id}__{identifier}"
            mapping[identifier] = new_id
            element.set("id", new_id)
    if not mapping:
        return
    for element in root.iter():
        for key, value in list(element.attrib.items()):
            if key == "id" or not isinstance(value, str) or "#" not in value:
                continue
            for old, new in mapping.items():
                value = value.replace(f"url(#{old})", f"url(#{new})")
                if value == f"#{old}":
                    value = f"#{new}"
            element.set(key, value)


def _placement_group(component: dict) -> tuple[StdET.Element, list[str]]:
    """Wrap one component's content in a translate group; return group + errors."""
    component_id = component["id"]
    svg_file = component["_dir"] / "component.svg"
    errors: list[str] = []
    if not svg_file.is_file():
        # Skip components without SVG content (e.g. LLM didn't generate
        # content for svg-native components).  Return an empty group.
        return StdET.Element("g"), []
    try:
        root = ET.parse(svg_file).getroot()
    except ET.ParseError as exc:
        return StdET.Element("g"), [f"{component_id}: XML parse failed: {exc}"]

    layout = component.get("source_layout_bounds") or []
    visual = component.get("source_visual_bounds") or layout
    if len(visual) != 4:
        return StdET.Element("g"), [f"{component_id}: missing source_visual_bounds"]
    # Use visual_bounds (1024 canvas space) for SVG validation,
    # because the crop produces SVGs in canvas pixel coordinates.
    width, height = int(visual[2]), int(visual[3])
    # Layout bounds (original space) for the translate position.
    lx, ly = round(layout[0]), round(layout[1]) if len(layout) == 4 else (0, 0)
    validation = validate_svg(svg_file, expected_size=(width, height))
    if not validation["valid"]:
        errors.extend(f"{component_id}: {error}" for error in validation["errors"])

    _prefix_ids(root, component_id)
    group = StdET.Element(
        "g",
        {
            "transform": f"translate({lx} {ly})",
            "data-component": component_id,
        },
    )
    for child in list(root):
        if _local_name(child.tag) in {"defs", "style"}:
            group.append(child)
            continue
        group.append(child)
    return group, errors


def assemble_project(project: Path, render: bool = True) -> dict:
    """Assemble validated component SVGs into ``output/assembled.svg``."""
    manifest = load_project_manifest(project)
    placements = _collect(project)
    if not placements:
        raise AssemblyError("No components to assemble.", {"components": []})

    report = {
        "screen": {"width": manifest.source.width, "height": manifest.source.height},
        "components": [],
        "assembled": False,
        "preview": None,
    }

    known = {component["id"] for component in placements}
    errors: list[str] = []
    groups: list[StdET.Element] = []

    for component in placements:
        component_errors: list[str] = []
        missing = [
            dependency
            for dependency in component.get("dependencies", [])
            if dependency not in known
        ]
        for dependency in missing:
            component_errors.append(
                f"{component['id']}: dependency {dependency!r} is missing"
            )

        group, group_errors = _placement_group(component)
        component_errors.extend(group_errors)
        if not component_errors:
            groups.append(group)

        report["components"].append(
            {
                "id": component["id"],
                "z_index": component.get("z_index", 0),
                "valid": not component_errors,
                "errors": component_errors,
            }
        )
        errors.extend(component_errors)

    report_path = project / "qa" / "assembly-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)

    if errors:
        report["errors"] = errors
        for stale in (
            project / "output" / "assembled.svg",
            project / "output" / "preview.png",
        ):
            stale.unlink(missing_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        record_stage(project, "assemble", "failed")
        raise AssemblyError(
            "Assembly blocked by the validation gate:\n- " + "\n- ".join(errors),
            report,
        )

    root = StdET.Element(
        f"{{{SVG_NS}}}svg",
        {
            "width": str(manifest.source.width),
            "height": str(manifest.source.height),
            "viewBox": f"0 0 {manifest.source.width} {manifest.source.height}",
        },
    )
    for group in groups:
        root.append(group)

    output = project / "output" / "assembled.svg"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(StdET.tostring(root, encoding="utf-8", xml_declaration=True))

    report["assembled"] = True
    report["output"] = str(output.relative_to(project))

    if render:
        preview = project / "output" / "preview.png"
        render_svg(
            output,
            preview,
            width=manifest.source.width,
            height=manifest.source.height,
        )
        report["preview"] = str(preview.relative_to(project))

    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    for component in placements:
        files = ["source.png", "component.svg", "preview.png"]
        if (component["_dir"] / "context.png").is_file():
            files.insert(1, "context.png")
        upsert_component(
            project,
            component["id"],
            status="completed",
            stage="completed",
            files=files,
            depends_on=component.get("dependencies", []),
        )
    record_stage(project, "assemble", "completed")
    return report
