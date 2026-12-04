"""Deterministic JSON helpers.

Two jobs:

* ``extract_json`` — pull a JSON document out of an LLM response that may wrap
  it in prose or a fenced code block.
* ``validate_instance`` — validate a parsed document against the subset of
  JSON Schema used by ``schemas/*.json``.  No third-party dependency is
  required; unsupported keywords are ignored rather than silently passing
  structural checks that we do implement.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)

_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def extract_json(text: str) -> Any:
    """Return the first JSON value found in ``text``.

    Raises ``ValueError`` when no JSON document can be parsed.
    """
    candidates = [match.strip() for match in _FENCE.findall(text)]
    candidates.append(text.strip())
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
        # Tolerate trailing prose by decoding only the leading document.
        try:
            decoder = json.JSONDecoder()
            value, _ = decoder.raw_decode(candidate)
            return value
        except json.JSONDecodeError:
            continue
    raise ValueError("No JSON document found in model output")


def _check_type(value: Any, expected: str | list[str]) -> bool:
    expected_types = expected if isinstance(expected, list) else [expected]
    return any(_TYPE_CHECKS.get(name, lambda _: True)(value) for name in expected_types)


def validate_instance(instance: Any, schema: dict, path: str = "$") -> list[str]:
    """Return a list of human-readable validation errors (empty means valid)."""
    errors: list[str] = []

    expected_type = schema.get("type")
    if expected_type and not _check_type(instance, expected_type):
        errors.append(f"{path}: expected type {expected_type}")
        return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in {schema['enum']}")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: missing required property '{key}'")
        properties = schema.get("properties", {})
        for key, value in instance.items():
            if key in properties:
                errors.extend(
                    validate_instance(value, properties[key], f"{path}.{key}")
                )
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected property '{key}'")
    elif isinstance(instance, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(instance):
                errors.extend(validate_instance(item, item_schema, f"{path}[{index}]"))
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
    elif isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']} chars")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: does not match pattern {schema['pattern']}")
        if schema.get("format") == "date-time":
            try:
                datetime.fromisoformat(instance)
            except ValueError:
                errors.append(f"{path}: not a valid ISO 8601 date-time")
    elif isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: above maximum {schema['maximum']}")

    return errors


def validate_against_schema(instance: Any, schema_path) -> list[str]:
    """Load a schema file and validate ``instance`` against it."""
    from pathlib import Path

    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    return validate_instance(instance, schema)
