import json
from datetime import datetime, timezone
from pathlib import Path


def log_event(project: Path, event: str, **details):
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **details
    }
    with (project / "events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_status(project: Path) -> dict:
    project_data = json.loads((project / "project.json").read_text())
    tasks = json.loads((project / "tasks.json").read_text())
    return {"project": project_data, "tasks": tasks}
