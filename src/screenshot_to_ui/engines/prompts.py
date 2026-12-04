from pathlib import Path


def load_prompt(project_root: Path, relative_path: str) -> str:
    path = project_root / "prompts" / relative_path
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.read_text(encoding="utf-8")
