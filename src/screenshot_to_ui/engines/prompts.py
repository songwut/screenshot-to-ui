"""Prompt loading with real reference resolution.

A file path inside a prompt is not enough: the loader must inject the contents
of every referenced document into the final prompt.  References come from two
places:

* paths passed explicitly by the caller, and
* ``prompts/...md`` paths written inside the task or reference text itself
  (for example ``Follow `prompts/system/analysis-modes.md```).

``build_prompt`` resolves both recursively, de-duplicates them, optionally
injects project manifest values and returns a content hash for reproducibility.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MANIFEST_KEYS = (
    "project_id",
    "project_name",
    "status",
    "analysis_mode",
    "mode_confirmed",
    "design_system",
)

# In-text references such as `prompts/system/analysis-modes.md`.
_REFERENCE_PATTERN = re.compile(r"prompts/[A-Za-z0-9_./-]+\.md")


@dataclass
class PromptBundle:
    text: str
    task_path: str
    references: dict[str, str] = field(default_factory=dict)
    content_hash: str = ""


def load_prompt(root: Path, relative_path: str) -> str:
    """Read a prompt file relative to the repository root."""
    path = _resolve_path(root, relative_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.read_text(encoding="utf-8")


def _resolve_path(root: Path, relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute():
        return candidate
    return root / candidate


def _normalize(relative_path: str) -> str:
    return Path(relative_path).as_posix().lstrip("./")


def _discover_references(text: str) -> list[str]:
    return sorted({_normalize(match) for match in _REFERENCE_PATTERN.findall(text)})


def _manifest_context(manifest: Any) -> dict:
    if manifest is None:
        return {}
    if hasattr(manifest, "model_dump"):
        data = manifest.model_dump(mode="json")
    elif isinstance(manifest, dict):
        data = manifest
    else:
        raise TypeError("manifest must be a mapping or pydantic model")
    return {key: data[key] for key in MANIFEST_KEYS if key in data}


def build_prompt(
    root: Path,
    task_path: str,
    references: Iterable[str] = (),
    context: str | None = None,
    manifest: Any = None,
) -> PromptBundle:
    """Compose a task prompt with the actual contents of its references."""
    task_rel = _normalize(task_path)
    task_text = load_prompt(root, task_rel)

    loaded: dict[str, str] = {}
    seen = {task_rel}
    pending: deque[str] = deque(_normalize(ref) for ref in references)
    pending.extend(_discover_references(task_text))

    while pending:
        rel = pending.popleft()
        if rel in seen:
            continue
        seen.add(rel)
        content = load_prompt(root, rel)
        loaded[rel] = content.rstrip()
        pending.extend(_discover_references(content))

    sections = [task_text.rstrip()]
    if loaded:
        sections.append("## Reference Instructions")
        for rel, content in loaded.items():
            sections.append(f"### {rel}\n\n{content}")

    manifest_data = _manifest_context(manifest)
    if manifest_data:
        sections.append("## Project Manifest")
        sections.append(
            "```json\n"
            + json.dumps(manifest_data, indent=2, ensure_ascii=False)
            + "\n```"
        )

    if context:
        sections.append("## Task Context")
        sections.append(context.rstrip())

    text = "\n\n".join(sections) + "\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return PromptBundle(
        text=text,
        task_path=task_rel,
        references=loaded,
        content_hash=digest,
    )
