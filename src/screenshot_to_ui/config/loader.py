"""Repository configuration loading.

Config lives in ``config/*.yaml`` at the repository root.  Loaders return plain
dictionaries and merge them over small built-in defaults so callers never crash
on a missing key.
"""

from __future__ import annotations

from pathlib import Path

import yaml

DEFAULTS: dict[str, dict] = {
    "app": {
        "projects_dir": "projects",
        "default_analysis_mode": "HYBRID",
        "analysis_mode": None,
        "design_system": {"grid_unit": 8},
        "default_crop_padding": 8,
        "default_worker_count": 1,
        "default_export_scales": [1, 2, 3],
        "retry_limit": 2,
    },
    "pipeline": {
        "stages": [
            "analyze",
            "tokens",
            "decompose",
            "refine",
            "crop",
            "build",
            "validate",
            "assemble",
            "qa",
            "export",
        ],
        "retry_limit": 2,
        "require_mode_confirmation": True,
    },
    "models": {"provider": "openai-compatible", "temperature": 0},
    "quality": {
        "visual_score_threshold": 0.9,
        "ssim_threshold": 0.9,
        "geometry_tolerance_px": 2,
    },
}


def find_repo_root(start: Path | None = None) -> Path:
    """Walk up from ``start`` (or this file) until ``pyproject.toml`` is found."""
    current = (start or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return current


def load_yaml(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise TypeError(f"Config must be a mapping: {path}")
    return data


def load_config(name: str, root: Path | None = None) -> dict:
    """Load ``config/{name}.yaml`` merged over the built-in defaults."""
    root = root or find_repo_root()
    merged = dict(DEFAULTS.get(name, {}))
    path = root / "config" / f"{name}.yaml"
    if path.is_file():
        merged.update(load_yaml(path))
    return merged


def app_config(root: Path | None = None) -> dict:
    return load_config("app", root)


def pipeline_config(root: Path | None = None) -> dict:
    return load_config("pipeline", root)


def models_config(root: Path | None = None) -> dict:
    return load_config("models", root)


def quality_config(root: Path | None = None) -> dict:
    return load_config("quality", root)
