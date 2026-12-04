import base64
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()


class LLMClient:
    def __init__(self):
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "local")
        self.model = os.environ["LLM_MODEL"]
        self.timeout = float(os.getenv("LLM_TIMEOUT", "300"))

    def complete(self, prompt: str, image: Path | None = None) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        if image:
            suffix = image.suffix.lower()
            mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else "image/png"
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{encoded}"},
                }
            )

        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": content}],
                "temperature": 0,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
