import json
from pathlib import Path
from PIL import Image


PROJECT_DIRS = [
    "source", "analysis", "crops/regions", "crops/components",
    "crops/icons", "components", "assembled", "exports/png",
    "exports/svg", "docs", "reports"
]


def create_project(projects_dir: Path, name: str, image_path: Path) -> Path:
    source = image_path.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    with Image.open(source) as image:
        width, height = image.size

    project = projects_dir / name
    if project.exists():
        raise FileExistsError(f"Project already exists: {project}")

    for directory in PROJECT_DIRS:
        (project / directory).mkdir(parents=True, exist_ok=True)

    target = project / "source" / f"original{source.suffix.lower()}"
    target.write_bytes(source.read_bytes())

    data = {
        "name": name,
        "status": "created",
        "canvas": {"width": width, "height": height},
        "source": str(target.relative_to(project)),
        "created_by": "screenshot-to-ui"
    }
    (project / "project.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    (project / "tasks.json").write_text(
        json.dumps({"tasks": []}, indent=2), encoding="utf-8"
    )
    (project / "events.jsonl").write_text(
        '{"event":"project_created"}\\n', encoding="utf-8"
    )
    return project
