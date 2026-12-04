"""Keeps prompt documents consistent with the single-source-of-truth contract."""

from screenshot_to_ui.config.loader import find_repo_root

ROOT = find_repo_root()
PROMPTS = ROOT / "prompts"


def _read(relative: str) -> str:
    return (PROMPTS / relative).read_text(encoding="utf-8")


def test_mode_policy_lives_only_in_analysis_modes():
    svg_rules = _read("system/svg-rules.md")
    # svg-rules must not redefine the modes; it only points at the policy file.
    assert "prompts/system/analysis-modes.md" in svg_rules
    assert "### 1. EXACT" not in svg_rules
    assert "### 3. HYBRID" not in svg_rules


def test_task_prompts_point_to_mode_policy():
    for relative in (
        "analysis/design-tokens.md",
        "analysis/decomposition.md",
        "generation/component-generation.md",
    ):
        text = _read(relative)
        assert "## Mode Policy" in text, relative
        assert "prompts/system/analysis-modes.md" in text, relative

    # Analysis runs before mode selection, so it points at the policy instead
    # of redefining it.
    analysis = _read("analysis/screenshot-analysis.md")
    assert "prompts/system/analysis-modes.md" in analysis


def test_analysis_modes_is_declared_single_source():
    text = _read("system/analysis-modes.md")
    assert "single source of truth" in text
    for mode in ("EXACT", "DESIGN", "HYBRID"):
        assert f"## {mode}" in text
