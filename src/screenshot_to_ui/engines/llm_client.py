import base64
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()


class LLMClient:
    """Thin OpenAI-compatible client for local/remote chat completion."""

    def __init__(self):
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "local")
        self.model = os.environ["LLM_MODEL"]
        self.timeout = float(os.getenv("LLM_TIMEOUT", "300"))
        self.reasoning_effort = os.getenv("LLM_REASONING_EFFORT") or None

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"}

    def probe(self) -> bool:
        """Return True when the endpoint answers; raise on unreachable servers.

        Uses GET /models (no model call, no tokens) so it is cheap and safe to
        run from ``doctor``.  ``httpx`` transport errors propagate to the
        caller (``httpx.ConnectError`` for an unreachable host).
        """
        response = httpx.get(
            f"{self.base_url}/models",
            headers=self._headers(),
            timeout=min(self.timeout, 10.0),
        )
        response.raise_for_status()
        return True

    def _content(self, path: Path) -> dict:
        suffix = path.suffix.lower()
        mime = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(suffix, "image/png")
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{encoded}"},
        }

    def complete(
        self,
        prompt: str,
        image: Path | None = None,
        schema: dict | None = None,
        context_image: Path | None = None,
    ) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        if image:
            content.append(self._content(image))
        if context_image:
            content.append(self._content(context_image))

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            "max_tokens": 16384,
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "schema": schema,
                    "strict": True,
                },
            }

        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers=self._headers(),
            json=payload,
            timeout=self.timeout * 2,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]

    def complete_structured(
        self,
        prompt: str,
        image: Path | None = None,
        context_image: Path | None = None,
        schema: dict | None = None,
        max_retries: int = 2,
    ) -> tuple[str, list[str]]:
        """Complete with JSON that must parse and validate, with a correction loop.

        Returns ``(raw_output, errors)``: ``errors`` is empty on success.  When
        the model's JSON fails to parse or fails ``schema``, the errors are fed
        back to the model (with the original prompt and image, so it can see
        what it got wrong) up to ``max_retries`` corrections.  The final raw
        output is always returned so the caller can persist it.
        """
        from screenshot_to_ui.validators.json_validator import (
            extract_json,
            validate_against_schema,
        )

        attempt_prompt = prompt
        raw = ""
        errors: list[str] = []
        attempts = 1 + max(0, max_retries)
        for attempt in range(attempts):
            raw = self.complete(
                attempt_prompt, image=image, context_image=context_image, schema=schema
            )
            try:
                document = extract_json(raw)
            except ValueError as exc:
                errors = [str(exc)]
            else:
                errors = [] if schema is None else validate_against_schema(document, schema)
            if not errors:
                return raw, []
            if attempt + 1 < attempts:
                attempt_prompt = self._correction_prompt(
                    prompt, raw, errors, image, context_image
                )
        return raw, errors

    @classmethod
    def _correction_prompt(
        cls,
        original_prompt: str,
        raw: str,
        errors: list[str],
        image: Path | None = None,
        context_image: Path | None = None,
    ) -> str:
        bullet_list = "\n".join(f"- {error}" for error in errors[:12])
        return (
            original_prompt
            + "\n\n"
            + "## CORRECTION REQUIRED\n"
            + "Your previous response did not pass validation. Errors:\n"
            + bullet_list
            + "\n\nYour previous response:\n"
            + raw
            + "\n\nReturn the corrected JSON document only, matching the "
            + "original task. Do not change any values that were already "
            + "correct."
        )
