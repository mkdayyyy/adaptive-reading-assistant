"""Gemini REST client: one HTTP request per call, with no hidden retries."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .models import GenerationConfig

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def load_env(path: str | Path) -> None:
    """Read literal settings without shell expansion or credential output."""
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep or name.strip() not in {"GEMINI_API_KEY", "GEMINI_GENERATION_MODEL", "GEMINI_EMBEDDING_MODEL"}:
            raise ValueError("Unsupported environment setting")
        value = value.strip()
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError("Unclosed environment quote")
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()
        os.environ.setdefault(name.strip(), value)


class GeminiClient:
    def __init__(self, config: GenerationConfig, api_key: str | None = None):
        self.config = config
        self._api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        if not self._api_key or self._api_key == "YOUR_KEY_HERE":
            raise ValueError("GEMINI_API_KEY is not configured")
        self._lock = threading.Lock()
        self._last_started = float("-inf")

    def redact(self, text: str) -> str:
        return text.replace(self._api_key, "[REDACTED]")

    def call(self, body: dict) -> dict:
        model = self.config.model.removeprefix("models/")
        endpoint = f"{BASE_URL}/models/{model}:generateContent"
        request = Request(endpoint, data=json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                          headers={"x-goog-api-key": self._api_key, "Content-Type": "application/json"})
        # Per-client pacing also applies to repair requests.
        with self._lock:
            wait = self.config.min_interval_seconds - (time.monotonic() - self._last_started)
            if wait > 0:
                time.sleep(wait)
            self._last_started = time.monotonic()
        started = time.perf_counter()
        status, error, raw = None, None, ""
        try:
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                status = response.status
                raw = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            status = exc.code
            raw = exc.read().decode("utf-8", errors="replace")
            error = f"HTTP_{status}"
        except (URLError, OSError, TimeoutError) as exc:
            error = type(exc).__name__
        raw = self.redact(raw)
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        return {"http_status": status, "transport_error": error, "raw_response_text": raw,
                "response_json": parsed, "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
