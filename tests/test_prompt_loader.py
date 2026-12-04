import pytest

from screenshot_to_ui.config.loader import find_repo_root
from screenshot_to_ui.core.manifest import create_project_manifest
from screenshot_to_ui.engines.prompts import build_prompt

ROOT = find_repo_root()


def test_build_prompt_injects_reference_contents():
    bundle = build_prompt(
        ROOT,
        "prompts/system/base.md",
        references=["prompts/system/svg-rules.md"],
    )
    svg_rules = (ROOT / "prompts" / "system" / "svg-rules.md").read_text(
        encoding="utf-8"
    )
    assert "## Reference Instructions" in bundle.text
    assert svg_rules.strip() in bundle.text
    assert bundle.task_path == "prompts/system/base.md"
    assert len(bundle.content_hash) == 64


def test_references_are_deduplicated():
    bundle = build_prompt(
        ROOT,
        "prompts/system/base.md",
        references=[
            "prompts/system/svg-rules.md",
            "./prompts/system/svg-rules.md",
        ],
    )
    assert list(bundle.references).count("prompts/system/svg-rules.md") == 1
    assert bundle.text.count("### prompts/system/svg-rules.md") == 1
    # svg-rules refers to the mode policy, which is auto-loaded exactly once.
    assert "prompts/system/analysis-modes.md" in bundle.references


def test_task_file_is_not_duplicated_as_reference():
    bundle = build_prompt(
        ROOT,
        "prompts/system/base.md",
        references=["prompts/system/base.md"],
    )
    assert bundle.references == {}


def test_manifest_values_are_injected():
    manifest = create_project_manifest("demo", "original.png", 800, 600)
    manifest.analysis_mode = "HYBRID"
    manifest.mode_confirmed = True

    bundle = build_prompt(ROOT, "prompts/system/base.md", manifest=manifest)
    assert "## Project Manifest" in bundle.text
    assert '"analysis_mode": "HYBRID"' in bundle.text
    assert '"mode_confirmed": true' in bundle.text


def test_missing_reference_raises():
    with pytest.raises(FileNotFoundError):
        build_prompt(
            ROOT,
            "prompts/system/base.md",
            references=["prompts/system/does-not-exist.md"],
        )


def test_in_text_references_are_loaded_automatically():
    bundle = build_prompt(ROOT, "prompts/analysis/decomposition.md")
    assert "prompts/system/analysis-modes.md" in bundle.references
    modes = (ROOT / "prompts/system/analysis-modes.md").read_text(encoding="utf-8")
    assert modes.strip() in bundle.text


def test_in_text_references_are_recursive_and_deduplicated():
    bundle = build_prompt(
        ROOT,
        "prompts/analysis/design-tokens.md",
        references=["prompts/system/analysis-modes.md"],
    )
    assert list(bundle.references).count("prompts/system/analysis-modes.md") == 1
    assert bundle.text.count("### prompts/system/analysis-modes.md") == 1
