import base64
import logging
import re
from typing import Optional

import requests

from config import settings

logger = logging.getLogger(__name__)

_LATEX_BLOCK_RE = re.compile(
    r"\$\$(.+?)\$\$|\\\[(.+?)\\\]|\\\((.+?)\\\)",
    re.DOTALL,
)


def normalize_image_base64(image_base64: str) -> str:
    """Strip data-URL prefix and whitespace from base64 payload."""
    if not image_base64 or not image_base64.strip():
        raise ValueError("image_base64 is required")
    raw = image_base64.strip()
    if "," in raw and raw.lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    return raw.replace("\n", "").replace("\r", "")


def extract_latex_from_response(text: str) -> str:
    """Extract LaTeX from model output (strip wrappers if present)."""
    if not text:
        return ""
    content = text.strip()
    for match in _LATEX_BLOCK_RE.finditer(content):
        block = next(g for g in match.groups() if g)
        if block:
            return block.strip()
    # Remove common markdown code fences
    content = re.sub(r"^```(?:latex|tex)?\s*", "", content, flags=re.IGNORECASE)
    content = re.sub(r"\s*```$", "", content)
    return content.strip()


class PaddleOCRVLClient:
    """Client for PaddleOCR-VL served via vLLM (OpenAI-compatible chat API)."""

    def __init__(self):
        self.base_url = settings.PADDLEOCR_VL_BASE_URL.rstrip("/")
        self.model = settings.PADDLEOCR_VL_MODEL
        self.api_key = settings.PADDLEOCR_VL_API_KEY
        self.timeout = settings.PADDLEOCR_VL_TIMEOUT
        self.prompt = settings.PADDLEOCR_VL_PROMPT

    @property
    def chat_completions_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def health_check(self) -> dict:
        """List models or probe chat endpoint availability."""
        models_url = self.base_url.replace("/v1", "") + "/v1/models"
        if self.base_url.endswith("/v1"):
            models_url = f"{self.base_url}/models"
        headers = self._headers()
        try:
            resp = requests.get(models_url, headers=headers, timeout=10)
            if resp.status_code == 200:
                return {"ok": True, "models_url": models_url, "detail": resp.json()}
            return {"ok": False, "models_url": models_url, "status": resp.status_code}
        except requests.RequestException as exc:
            return {"ok": False, "models_url": models_url, "error": str(exc)}

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def recognize_formula_latex(
        self,
        image_base64: str,
        mime_type: str = "image/jpeg",
        prompt: Optional[str] = None,
    ) -> str:
        """
        Call PaddleOCR-VL vLLM service and return recognized LaTeX text.
        """
        b64 = normalize_image_base64(image_base64)
        # Validate base64
        try:
            base64.b64decode(b64, validate=True)
        except Exception as exc:
            raise ValueError(f"Invalid base64 image data: {exc}") from exc

        user_prompt = prompt or self.prompt
        image_url = f"data:{mime_type};base64,{b64}"

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": image_url},
                        },
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": 2048,
        }

        try:
            response = requests.post(
                self.chat_completions_url,
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            if isinstance(content, list):
                # Some APIs return content parts
                parts = []
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        parts.append(part.get("text", ""))
                content = "\n".join(parts)
            latex = extract_latex_from_response(str(content))
            if not latex:
                raise RuntimeError("OCR returned empty LaTeX")
            return latex
        except requests.RequestException as exc:
            logger.error("PaddleOCR-VL request failed: %s", exc)
            raise RuntimeError(f"PaddleOCR-VL service error: {exc}") from exc
        except (KeyError, IndexError) as exc:
            logger.error("Unexpected PaddleOCR-VL response: %s", exc)
            raise RuntimeError(f"Invalid PaddleOCR-VL response: {exc}") from exc


ocr_client = PaddleOCRVLClient()
