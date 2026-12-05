"""Application config loader.

Reads ``config/app.yaml`` (or ``config/app.json``) for pipeline settings.
Defaults are applied when the file is missing or a key is absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

# Default pipeline settings.
DEFAULTS = {
    "canvas_size": 1024,
    "retry_limit": 2,
    "default_analysis_mode": "HYBRID",
    "max_llm_tokens": 8192,
    "projects_dir": "projects",
}


def find_repo_root() -> Path:
    """Find the repository root (where .git or config/ lives)."""
    here = Path.cwd()
    while True:
        if (here / ".git").exists() or (here / "config").is_dir():
            return here.resolve()
        parent = here.parent
        if parent == here:
            return here.resolve()
        here = parent


def app_config(repo_root: Path | None = None) -> dict:
    """Return pipeline config from ``config/app.yaml`` (or defaults)."""
    if repo_root is None:
        repo_root = find_repo_root()
    config_path = repo_root / "config" / "app.yaml"
    if config_path.is_file():
        try:
            return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            pass
    return dict(DEFAULTS)


def canvas_size(repo_root: Path | None = None) -> int:
    """Return the canvas size for preprocessing (default 1024)."""
    return int(app_config(repo_root).get("canvas_size", DEFAULTS["canvas_size"]))
