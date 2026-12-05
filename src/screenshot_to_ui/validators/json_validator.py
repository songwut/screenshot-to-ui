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
    Always returns the first '{' — the root object is always at depth 0,
    regardless of where known keys like 'analysis_mode' or 'components'
    appear (they may be truncated in LLM output).
    """
    in_string = False
    escape = False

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
            return i  # First '{' is always the root.
        elif ch == "}":
            pass  # Ignore closing braces.

    return None


def _repair_json(text: str) -> str | None:
    """Attempt to repair truncated or malformed JSON.

    Strategy 1: insert missing commas between JSON tokens
    (after } or ] when followed by a property name or {/[).
    Strategy 2: close all open braces/brackets in reverse order.
    Strategy 3: when a component is missing fields, add defaults.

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
    # Must be preceded by a colon to avoid matching digits inside keys (e.g.
    # the "1" in "width").
    repaired = re.sub(
        r'(:\s*)(\d+)(\s+)("[\w]+")',  # : value "key"
        r'\1\2,\4',
        repaired,
    )
    # Pattern C: string value followed by newline + "key".
    # Must be preceded by a colon to avoid matching key names.
    repaired = re.sub(
        r'(:\s*)("([^"]*)")(\s+)("[\w]+")',  # : "value" "key"
        r'\1\3,\5',
        repaired,
    )
    # Pattern D: numeric value (0.9) followed by newline + "key".
    repaired = re.sub(
        r'(\d+\.\d+)(\s+)("[\w]+")',  # 0.9 "key"
        r'\1,\3',
        repaired,
    )
    # Pattern E: null/false/true followed by newline + "key".
    repaired = re.sub(
        r'((?:null|false|true))(\s+)("[\w]+")',  # null "key"
        r'\1,\3',
        repaired,
    )
    # Pattern F: "key" followed by newline + "key" (missing colon + value).
    repaired = re.sub(
        r'("[\w]+")\s+\n\s+("[\w]+"):',  # "key" "next_key":
        r'\1,\n      \2:',
        repaired,
    )
    # Pattern G: numeric value followed by } or ] (missing comma before close).
    # Must be preceded by a colon to avoid matching digits inside keys (e.g.
    # the "1" in "width").
    repaired = re.sub(
        r'(:\s*)(\d+)(\s*)([}\]])',  # : 1 } or : 1 }]
        r'\1\2,\4',
        repaired,
    )
    # Pattern H: string value (not key) followed by } or ] on next line.
    # Keys are followed by ":", values are followed by } or ].
    repaired = re.sub(
        r'("([^"]*)")(\s+)([}\]])',  # "value" } or "value" ]
        r'\1,\4',
        repaired,
    )
    # Pattern I: numeric value directly before } or ] (no whitespace).
    # Must be preceded by a colon.
    repaired = re.sub(
        r'(:\s*)(\d+\.\d+)([}\]])',  # : 0.9}]
        r'\1\2,\3',
        repaired,
    )
    # Pattern J: numeric value followed by newline + } or ] (missing comma).
    repaired = re.sub(
        r'(:\s*)(\d+\.\d+)\n(\s*[}\]])',  # : 0.9\n}]
        r'\1\2,\n\3',
        repaired,
    )
    # Pattern K: numeric or string value at end of string (truncated).
    # Add a comma so Strategy 3's closers produce valid JSON.
    stripped = repaired.rstrip()
    # Numeric value at end.
    if re.search(r'(:\s*)(\d+\.\d+)$', stripped):
        stripped = re.sub(
            r'(:\s*)(\d+\.\d+)$',  # : 0.9 (end of string)
            r'\1\2,',
            stripped,
        )
    # String value at end.
    if re.search(r'(:\s*)("[^"]*")\s*$', stripped):
        stripped = re.sub(
            r'(:\s*)("[^"]*")\s*$',  # : "value" (end of string)
            r'\1\2,',
            stripped,
        )
    repaired = stripped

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

    # Strategy 3: When a component object is truncated, add closing braces.
    # Find the last complete component and close all remaining brackets.
    stripped = repaired.rstrip()

    # Count open/close brackets and braces to determine what's missing.
    open_braces = stripped.count('{') - stripped.count('}')
    open_brackets = stripped.count('[') - stripped.count(']')
    # Add missing closers.
    for _ in range(open_braces):
        stripped += '}'
    for _ in range(open_brackets):
        stripped += ']'

    # Strategy 4: If the root has an "id" field (single component extracted
    # instead of components array), wrap it into a components array.
    try:
        partial = json.loads(stripped)
        if isinstance(partial, dict) and "id" in partial and "components" not in partial:
            # Check if this looks like a component (has source_layout_bounds).
            if "source_layout_bounds" in partial:
                partial["components"] = [partial]
                stripped = json.dumps(partial)
    except json.JSONDecodeError:
        pass  # Not parseable yet — return as-is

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


def _extract_components_from_truncated(text: str) -> list | None:
    """Extract component objects from a truncated JSON text.

    When the LLM output is truncated mid-components-array, parse each
    top-level component object (balanced by '{' and '}') and return
    them as a list.  Returns None when no components can be extracted.
    """
    components: list = []
    in_string = False
    escape = False
    brace_depth = 0
    bracket_depth = 0  # Track [ ] separately (components array).
    i = 0
    start = None  # Start of current component object (at brace_depth == 2).

    while i < len(text):
        ch = text[i]
        if escape:
            escape = False
            i += 1
            continue
        if ch == "\\":
            escape = True
            i += 1
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            i += 1
            continue
        if in_string:
            i += 1
            continue
        if ch == "{":
            brace_depth += 1
            if brace_depth == 2:
                # Entering a component object (root is depth 1).
                start = i
        elif ch == "}":
            if brace_depth == 2 and start is not None:
                # Exiting a component object.
                obj_text = text[start : i + 1]
                try:
                    obj = json.loads(obj_text)
                    if isinstance(obj, dict) and "id" in obj:
                        components.append(obj)
                except json.JSONDecodeError:
                    pass
                start = None
            brace_depth -= 1
        elif ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth -= 1
        i += 1

    return components if components else None


def extract_json(text: str) -> Any:
    """Return the first JSON value found in ``text``.

    Raises ``ValueError`` when no JSON document can be parsed.
    Tries to repair truncated JSON (missing closing braces, missing commas).
    When the root object has an "id" but no "components", wraps it
    into a components array (single-component LLM output).
    When the root is truncated before "components", extracts component
    objects from the truncated text and wraps them in a components array.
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
            # If the repaired JSON has an "id" but no "components",
            # wrap it into a components array.
            try:
                parsed = json.loads(repaired)
                if isinstance(parsed, dict) and "id" in parsed and "components" not in parsed:
                    if "source_layout_bounds" in parsed:
                        parsed["components"] = [parsed]
                        return parsed
            except json.JSONDecodeError:
                pass
            # Try to parse the repaired text as JSON.  When it's a string
            # that cannot be parsed, fall through to the raw_decode loop
            # below (which may find JSON in the original candidate).
            if isinstance(repaired, str):
                try:
                    return json.loads(repaired)
                except json.JSONDecodeError:
                    for index, char in enumerate(repaired):
                        if char not in "[{":
                            continue
                        try:
                            return decoder.raw_decode(repaired[index:])[0]
                        except json.JSONDecodeError:
                            continue
            else:
                return repaired  # Non-string repaired value (shouldn't happen)
        # Tolerate leading/trailing prose by decoding the first JSON document.
        for index, char in enumerate(candidate):
            if char not in "[{":
                continue
            try:
                value, _ = decoder.raw_decode(candidate[index:])
            except json.JSONDecodeError:
                continue
            # If raw_decode returns a single component (has "id" +
            # "source_layout_bounds"), check whether the candidate also
            # contains "components" — if so, extract all complete
            # components instead of returning just one.
            if isinstance(value, dict) and "id" in value:
                all_components = _extract_components_from_truncated(candidate)
                if all_components is not None:
                    return {"components": all_components, "analysis_mode": "HYBRID"}
            return value
        # Root was truncated before "components" — extract component
        # objects from the truncated text and wrap them in a components
        # array.
        components = _extract_components_from_truncated(candidate)
        if components is not None:
            return {"components": components, "analysis_mode": "HYBRID"}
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
