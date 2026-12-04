"""Contract tests for the LLM pipeline.

A stub OpenAI-compatible server (``http.server`` in a thread) stands in for the
real model, so the tests exercise exactly the same HTTP contract the CLI uses:
message shape, ``reasoning_effort``, ``response_format`` (JSON schema), the
JSON recovery helpers and the deterministic prompt composition.
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from screenshot_to_ui.config.loader import find_repo_root
from screenshot_to_ui.core.decomposition import (
    load_decomposition,
    validate_decomposition,
)
from screenshot_to_ui.core.manifest import set_analysis_mode
from screenshot_to_ui.core.project import create_project
from screenshot_to_ui.engines.llm_client import LLMClient
from screenshot_to_ui.engines.prompts import build_prompt
from screenshot_to_ui.validators.json_validator import (
    extract_json,
    validate_against_schema,
)

ROOT = find_repo_root()


class _StubHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence test noise
        pass

    def do_GET(self):
        body = json.dumps({"object": "list", "data": [{"id": self.server.model_id}]})
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        request = json.loads(self.rfile.read(length))
        self.server.requests.append(request)
        content = self.server.responses.pop(0)
        body = json.dumps(
            {
                "object": "chat.completion",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": content}}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def llm(tmp_path, monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _StubHandler)
    server.model_id = "stub-model"
    server.requests = []
    server.responses = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("LLM_API_KEY", "stub")
    monkeypatch.setenv("LLM_MODEL", server.model_id)
    monkeypatch.setenv("LLM_TIMEOUT", "30")
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    image = tmp_path / "sample.png"
    Image.new("RGB", (64, 48), "white").save(image)
    server.image = image
    yield server
    server.shutdown()
    thread.join()
    monkeypatch.undo()


def _sample_project(tmp_path, size=(1600, 1200)):
    source = tmp_path / "shot.png"
    Image.new("RGB", size, "white").save(source)
    return create_project(tmp_path / "projects", "contract-demo", source)


def _analysis_document() -> dict:
    return {
        "canvas": {"width": 1600, "height": 1200},
        "layout_type": "card grid",
        "background": "gradient",
        "regions": [
            {"id": "card-001", "type": "card", "layout_bounds": [300, 220, 665, 370]}
        ],
        "typography": [],
        "colors": [],
        "observations": [],
        "uncertainties": [],
    }


def _decomposition_document() -> dict:
    return {
        "analysis_mode": "HYBRID",
        "components": [
            {
                "id": "card-001",
                "name": "card one",
                "type": "card",
                "source_layout_bounds": [300, 220, 665, 370],
                "source_visual_bounds": [300, 220, 665, 370],
                "source_crop_bounds": [300, 220, 665, 370],
                "parent_id": None,
                "children": [],
                "z_index": 1,
                "dependencies": [],
                "needs_context": False,
                "generation_method": "svg-native",
                "confidence": 0.9,
            }
        ],
    }


# --- LLM client contract ------------------------------------------------------


def test_client_sends_contract(llm):
    client = LLMClient()
    llm.responses.append('{"ok": true}')

    result = client.complete("ping")

    assert result == '{"ok": true}'
    request = llm.requests[0]
    assert request["model"] == "stub-model"
    assert request["temperature"] == 0
    assert "reasoning_effort" not in request
    assert "response_format" not in request
    assert request["messages"][0]["role"] == "user"


def test_client_reasoning_effort_env(llm, monkeypatch):
    monkeypatch.setenv("LLM_REASONING_EFFORT", "medium")
    llm.responses.append('{"ok": true}')

    LLMClient().complete("ping")

    assert llm.requests[0]["reasoning_effort"] == "medium"


def test_client_sends_image_and_schema(llm):
    llm.responses.append('{"ok": true}')

    LLMClient().complete("analyze", llm.image, schema={"type": "object"})

    request = llm.requests[0]
    content = request["messages"][0]["content"]
    assert content[0]["type"] == "text"
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert request["response_format"]["type"] == "json_schema"


def test_probe_roundtrip(llm):
    llm.responses.append("ok")
    assert LLMClient().probe() is True


def test_probe_reports_unreachable(monkeypatch):
    import httpx

    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_API_KEY", "stub")
    monkeypatch.setenv("LLM_MODEL", "stub-model")
    monkeypatch.setenv("LLM_TIMEOUT", "2")
    with pytest.raises(httpx.ConnectError):
        LLMClient().probe()


def test_complete_structured_sends_full_image(llm):
    llm.responses.append('{"ok": true}')

    LLMClient().complete_structured("analyze", image=llm.image, max_retries=0)

    request = llm.requests[0]
    content = request["messages"][0]["content"]
    assert content[1]["type"] == "image_url"
    url = content[1]["image_url"]["url"]
    # The full source image must arrive, untrimmed and unre-encoded.
    assert url == "data:image/png;base64," + base64.b64encode(
        llm.image.read_bytes()
    ).decode("ascii")


def test_complete_structured_corrects_and_succeeds(llm):
    schema = {
        "type": "object",
        "required": ["a"],
        "properties": {"a": {"type": "integer"}},
    }
    llm.responses.append('{"a": "not a number"}')  # fails validation
    llm.responses.append('{"a": 1}')  # corrected, passes

    raw, errors = LLMClient().complete_structured(
        "task", image=llm.image, schema=schema, max_retries=1
    )

    assert errors == []
    assert json.loads(raw) == {"a": 1}
    assert len(llm.requests) == 2
    retry_text = llm.requests[1]["messages"][0]["content"][0]["text"]
    assert "CORRECTION REQUIRED" in retry_text
    # The retry re-sends the same image and the previous (bad) response.
    assert llm.requests[1]["messages"][0]["content"][1]["type"] == "image_url"
    assert '{"a": "not a number"}' in retry_text


def test_complete_structured_reports_when_never_valid(llm):
    schema = {
        "type": "object",
        "required": ["a"],
        "properties": {"a": {"type": "integer"}},
    }
    llm.responses.extend(['{"a": "wrong"}'] * 3)

    raw, errors = LLMClient().complete_structured(
        "task", schema=schema, max_retries=2
    )

    assert raw == '{"a": "wrong"}'
    assert len(errors) > 0
    assert len(llm.requests) == 3


# --- prompt composition -------------------------------------------------------


def test_analysis_prompt_injects_references_and_manifest(llm, tmp_path):
    project = _sample_project(tmp_path)
    manifest = set_analysis_mode(project, "hybrid")
    bundle = build_prompt(
        ROOT,
        "prompts/analysis/screenshot-analysis.md",
        references=["prompts/system/base.md", "prompts/system/analysis-modes.md"],
        manifest=manifest,
        context="The source image canvas is exactly 1600x1200 pixels.",
    )

    assert "Reference Instructions" in bundle.text
    assert "prompts/system/base.md" in bundle.text
    assert "prompts/system/analysis-modes.md" in bundle.text
    assert '"analysis_mode": "HYBRID"' in bundle.text
    assert "1600x1200" in bundle.text
    assert bundle.content_hash


def test_decomposition_prompt_injects_analysis_document(llm, tmp_path):
    project = _sample_project(tmp_path)
    manifest = set_analysis_mode(project, "hybrid")
    analysis = project / "analysis" / "screenshot-analysis.json"
    analysis.parent.mkdir(parents=True, exist_ok=True)
    analysis.write_text(
        json.dumps(_analysis_document(), indent=2), encoding="utf-8"
    )

    bundle = build_prompt(
        ROOT,
        "prompts/analysis/decomposition.md",
        references=[
            "prompts/system/base.md",
            "prompts/system/analysis-modes.md",
            "prompts/system/svg-rules.md",
        ],
        manifest=manifest,
        context=(
            "The source image canvas is exactly 1600x1200 pixels.\n"
            "Screenshot analysis JSON:\n" + analysis.read_text(encoding="utf-8")
        ),
    )

    assert "Screenshot analysis JSON" in bundle.text
    assert '"layout_type": "card grid"' in bundle.text
    assert "prompts/system/svg-rules.md" in bundle.text
    assert bundle.content_hash


# --- JSON recovery -------------------------------------------------------------


def test_extract_json_tolerates_prose_and_fences():
    document = json.dumps({"canvas": {"width": 1, "height": 2}})
    assert extract_json(document) == {"canvas": {"width": 1, "height": 2}}
    assert extract_json("Sure!\n```json\n" + document + "\n```\nDone.") == {
        "canvas": {"width": 1, "height": 2}
    }
    assert extract_json("prefix " + document + " suffix") == {
        "canvas": {"width": 1, "height": 2}
    }
    with pytest.raises(ValueError):
        extract_json("no json here at all")


def test_extract_json_rejects_truncated_document():
    with pytest.raises(ValueError):
        extract_json('{"canvas": {"width": ')


def test_validate_schema_required_and_types():
    schema = {
        "type": "object",
        "required": ["a", "b"],
        "properties": {
            "a": {"type": "integer"},
            "b": {"type": "string", "minLength": 1},
        },
    }
    assert validate_against_schema({"a": 1, "b": "x"}, schema) == []
    errors = validate_against_schema({"a": 1.5}, schema)
    assert any("b" in error for error in errors)
    assert any("a" in error for error in errors)


# --- decomposition document ----------------------------------------------------


def test_decomposition_models_roundtrip(tmp_path):
    document = _decomposition_document()
    assert validate_decomposition(document) == []
    path = tmp_path / "analysis" / "decomposition.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    loaded = load_decomposition(tmp_path / "analysis" if False else tmp_path)
    assert loaded.mode == "HYBRID"
    assert loaded.components[0].id == "card-001"


def test_decomposition_validator_reports_gaps():
    errors = validate_decomposition({"analysis_mode": "HYBRID"})
    assert any("components" in error for error in errors)
    errors = validate_decomposition(
        {"analysis_mode": "WRONG", "components": []}
    )
    assert any("analysis_mode" in error for error in errors)
