from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path


def _append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_event(project: Path, event: str, **details) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        **details,
    }
    _append_jsonl(project / "logs" / "events.jsonl", record)


def log_stage(project: Path, stage: str, status: str, **details) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "stage": stage,
        "status": status,
        **details,
    }
    _append_jsonl(project / "logs" / "pipeline.jsonl", record)


def read_status(project: Path) -> dict:
    from screenshot_to_ui.core.manifest import load_project_manifest

    manifest = load_project_manifest(project)
    return manifest.model_dump(mode="json")
