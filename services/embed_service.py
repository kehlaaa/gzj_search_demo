import json
import logging
from typing import List

import requests

from config import settings

logger = logging.getLogger(__name__)


def encode_text(text: str) -> List[float]:
    """Encode LaTeX / formula text into a dense vector (OpenAI embeddings API)."""
    if not text or not text.strip():
        raise ValueError("LaTeX text is empty, cannot encode")

    url = settings.TEXT_EMBED_URL.rstrip("/")
    if not url.endswith("/embeddings"):
        url = f"{url}/embeddings"

    payload = {
        "model": settings.TEXT_EMBED_MODEL,
        "input": [text.strip()],
    }
    headers = {"Content-Type": "application/json"}

    try:
        response = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=settings.TEXT_EMBED_TIMEOUT,
        )
        response.raise_for_status()
        body = response.json()
        return body["data"][0]["embedding"]
    except (requests.RequestException, KeyError, json.JSONDecodeError) as exc:
        logger.error("Text embedding failed: %s", exc)
        raise RuntimeError(f"Text embedding service error: {exc}") from exc
