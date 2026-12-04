"""Keep the docs honest.

The docs promise file paths, schema names, prompts and CLI commands that the
reader can actually find.  These tests fail when the docs drift from the
real repository layout, so a renamed file or dropped command is caught in CI.
"""

from __future__ import annotations

import re

from screenshot_to_ui.config.loader import find_repo_root

ROOT = find_repo_root()
DOCS = ROOT / "docs"


def _doc_lines(name: str) -> str:
    path = DOCS / name
    assert path.is_file(), f"missing doc: {name}"
    return path.read_text(encoding="utf-8")


def _referenced_paths(text: str) -> list[str]:
    """Backtick-quoted tokens that look like relative file paths."""
    return [
        token
        for token in re.findall(r"`([^`]+)`", text)
        if "/" in token and not token.startswith(("http", "/", "127."))
    ]


# Token prefixes that are relative to the project directory, not the repo.
_PROJECT_RELATIVE = (
    "analysis/",
    "components/",
    "output/",
    "qa/",
    "source/",
    "logs/",
    "previews/",
)


def _repo_or_project_path(token: str):
    if token.startswith(_PROJECT_RELATIVE):
        return None  # lives inside projects/<name>/; checked structurally only
    return ROOT / token


def test_pipeline_doc_paths_exist():
    text = _doc_lines("pipeline.md")
    for token in _referenced_paths(text):
        if token.startswith("projects/<") or "dashboard1" in token:
            continue
        path = _repo_or_project_path(token)
        if path is not None:
            assert path.is_file(), f"pipeline.md references {token}"


def test_data_contracts_schemas_and_docs_exist():
    text = _doc_lines("data-contracts.md")
    for name in ("manifest", "analysis", "decomposition"):
        assert (ROOT / "schemas" / f"{name}.schema.json").is_file()
    for token in _referenced_paths(text):
        if "projects/<" in token or "<id>" in token or token.endswith("/"):
            continue
        path = _repo_or_project_path(token)
        if path is not None:
            assert path.is_file(), f"data-contracts.md references {token}"


def test_development_paths_and_commands():
    text = _doc_lines("development.md")
    for token in _referenced_paths(text):
        if token.startswith(("src/screenshot_to_ui", "prompts", "schemas", "config")):
            # directory or file; allow directories
            path = ROOT / token
            assert path.exists(), f"development.md references {token}"
            if "." in token.split("/")[-1]:
                assert path.is_file(), f"development.md expects file {token}"
        elif token.startswith(("tests/", "docs/", ".env")):
            path = ROOT / token
            if token == ".env":
                continue
            assert path.exists(), f"development.md references {token}"

    for command in (
        "new",
        "set-mode",
        "analyze",
        "decompose",
        "crop",
        "build",
        "validate",
        "assemble",
        "preview",
        "status",
        "doctor",
    ):
        assert f"screenshot-ui {command}" in text, f"development.md missing {command}"


def test_analysis_modes_doc_is_authoritative():
    text = (ROOT / "prompts" / "system" / "analysis-modes.md").read_text(
        encoding="utf-8"
    )
    assert "EXACT" in text and "DESIGN" in text and "HYBRID" in text
