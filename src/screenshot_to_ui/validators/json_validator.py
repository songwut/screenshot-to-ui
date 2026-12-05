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


def _find_root_brace(text: str) -> int | None:
    """Find the position of the root '{' in a (possibly truncated) JSON text.

    Returns the index of the root opening brace, or None if no JSON found.
    Prefers a brace that contains known top-level keys like 'analysis_mode'
    or 'components' (used by decomposition output).
    """
    in_string = False
    escape = False
    depth = 0
    root = None
    root_key_pos = None

    # Scan for known root keys: "analysis_mode" or "components"
    for i in range(len(text) - 15):
        if text[i:i+15] == '"analysis_mode"' or text[i:i+10] == '"components"':
            root_key_pos = i
            break

    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
            if depth == 1:
                root = i
                # If this brace contains the root key, return it.
                if root_key_pos is not None:
                    rest = text[i:]
                    if '"analysis_mode"' in rest or '"components"' in rest:
                        return i
        elif ch == "}":
            depth -= 1

    return root


def _repair_json(text: str) -> str | None:
    """Attempt to repair truncated or malformed JSON.

    Strategy 1: insert missing commas between JSON tokens
    (after } or ] when followed by a property name or {/[).
    Strategy 2: close all open braces/brackets in reverse order.

    Returns repaired text or None if no repair possible.
    """
    # Strategy 1: Insert missing commas.
    # Pattern A: whitespace/newline between } or ] and { or [ or "key".
    repaired = re.sub(
        r'([}\]])\s+("[\w]+")',  # } "key" or ] "key"
        r'\1,\2',
        text,
    )
    repaired = re.sub(
        r'([}\]])\s+([{\[])',  # } { or } [ or ] { or ] [
        r'\1,\2',
        repaired,
    )
    # Pattern B: value followed by newline + "key" (missing comma between props).
    repaired = re.sub(
        r'(\d+|\])(\s+)("[\w]+")',  # value "key" or ] "key"
        r'\1,\3',
        repaired,
    )
    # Pattern C: string value followed by newline + "key".
    repaired = re.sub(
        r'("[\w]+")(\s+)("[\w]+")',  # "value" "key"
        r'\1,\3',
        repaired,
    )

    depth = 0
    in_string = False
    escape = False
    brace_stack = []  # tracks '{' and '[' positions

    for i, ch in enumerate(repaired):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            depth += 1
            brace_stack.append((ch, i))
        elif ch in "}]":
            depth -= 1

    if depth <= 0:
        return repaired  # Not truncated — return comma-repaired text

    root = _find_root_brace(repaired)
    if root is None:
        return None

    # Close all open braces/brackets in reverse order
    stripped = repaired.rstrip()

    while brace_stack:
        char, _ = brace_stack.pop()
        close = "}" if char == "{" else "]"
        stripped += close

    return stripped


def _try_parse_with_repair(text: str) -> Any | None:
    """Try the repaired JSON; return parsed value or None."""
    repaired = _repair_json(text)
    if repaired is None:
        return None
    try:
        return json.loads(repaired)
    except json.JSONDecodeError:
        return None


def extract_json(text: str) -> Any:
    """Return the first JSON value found in ``text``.

    Raises ``ValueError`` when no JSON document can be parsed.
    Tries to repair truncated JSON (missing closing braces, missing commas).
    """
    candidates = [match.strip() for match in _FENCE.findall(text)]
    candidates.append(text.strip())
    decoder = json.JSONDecoder()
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
        # Try to repair truncated JSON.
        repaired = _try_parse_with_repair(candidate)
        if repaired is not None:
            return repaired
        # Tolerate leading/trailing prose by decoding the first JSON document.
        for index, char in enumerate(candidate):
            if char not in "[{":
                continue
            try:
                value, _ = decoder.raw_decode(candidate[index:])
            except json.JSONDecodeError:
                continue
            return value
    raise ValueError("No JSON document found in model output")


def _as_number(value: Any, expected: str) -> Any:
    """Coerce numeric strings (e.g. ``"800"``) for number checks.

    LLM JSON with ``strict: true`` should not contain numeric strings, but the
    correction loop must report them as errors rather than crash the checks.
    """
    if expected in ("number", "integer") and isinstance(value, str):
        text = value.strip()
        try:
            return float(text) if expected == "number" else int(text)
        except ValueError:
            return value
    return value


def _check_type(value: Any, expected: str | list[str]) -> bool:
    expected_types = expected if isinstance(expected, list) else [expected]
    return any(
        _TYPE_CHECKS.get(name, lambda _: True)(_as_number(value, name))
        for name in expected_types
    )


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
    elif isinstance(instance, str) and schema.get("type") in ("number", "integer"):
        try:
            value = float(instance.strip())
        except ValueError:
            value = None
        if value is None:
            errors.append(f"{path}: {instance!r} is not a number")
        else:
            if "minimum" in schema and value < schema["minimum"]:
                errors.append(f"{path}: below minimum {schema['minimum']}")
            if "maximum" in schema and value > schema["maximum"]:
                errors.append(f"{path}: above maximum {schema['maximum']}")

    return errors


def validate_against_schema(instance: Any, schema) -> list[str]:
    """Validate ``instance`` against ``schema``.

    ``schema`` is either a parsed dict or a path to a JSON schema file.
    """
    from pathlib import Path

    if not isinstance(schema, dict):
        schema = json.loads(Path(schema).read_text(encoding="utf-8"))
    return validate_instance(instance, schema)
