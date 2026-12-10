"""One JSON-returning chat call across providers.

- groq (dev): OpenAI-compatible endpoint https://api.groq.com/openai/v1, Bearer GROQ_API_KEY,
  default model openai/gpt-oss-20b (Groq production model list, checked 2026-12-10).
- ollama (prod/local): POST {OLLAMA_BASE_URL}/api/chat with format=json.
- openrouter: OpenAI-compatible, Bearer OPENROUTER_API_KEY.
"""
from __future__ import annotations

import json
import random
import time
from typing import Any, Callable, Dict, List, Optional

import requests


class LLMError(RuntimeError):
    pass


def _parse_json(text: str) -> Dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError(f"model did not return JSON: {text[:200]}")
    return json.loads(text[start : end + 1])


class JsonLLM:
    def __init__(
        self,
        provider: str,
        *,
        model: str,
        api_key: str = "",
        base_url: str = "",
        timeout_s: float = 60,
        max_retries: int = 3,
        session: Optional[requests.Session] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider = provider.lower()
        if self.provider in {"groq", "openrouter"} and not api_key:
            raise LLMError(f"{self.provider.upper()}_API_KEY is not set")
        self.model, self.api_key, self.base_url = model, api_key, base_url.rstrip("/")
        self.timeout_s, self.max_retries = timeout_s, max_retries
        self.http = session or requests.Session()
        self._sleep = sleep

    def _request(self, messages: List[Dict[str, str]]) -> requests.Response:
        if self.provider == "ollama":
            return self.http.post(
                f"{self.base_url}/api/chat",
                json={"model": self.model, "messages": messages, "format": "json", "stream": False,
                      "options": {"temperature": 0.2}},
                timeout=self.timeout_s,
            )
        return self.http.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "messages": messages, "temperature": 0.2,
                  "response_format": {"type": "json_object"}},
            timeout=self.timeout_s,
        )

    def complete_json(self, system: str, user: str) -> Dict[str, Any]:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in range(self.max_retries + 1):
            resp = self._request(messages)
            if resp.status_code == 200:
                body = resp.json()
                content = (body.get("message") or {}).get("content") if self.provider == "ollama" \
                    else body["choices"][0]["message"]["content"]
                return _parse_json(content or "")
            if resp.status_code in {429, 500, 502, 503} and attempt < self.max_retries:
                self._sleep(min(20.0, 2 ** attempt) + random.uniform(0, 0.5))
                continue
            raise LLMError(f"{self.provider} HTTP {resp.status_code}: {resp.text[:300]}")
        raise LLMError("retries exhausted")


def get_llm(settings=None) -> JsonLLM:
    if settings is None:
        from config import settings as _s

        settings = _s
    p = settings.llm_provider.lower()
    if p == "groq":
        return JsonLLM("groq", model=settings.groq_model, api_key=settings.groq_api_key, base_url=settings.groq_base_url)
    if p == "ollama":
        return JsonLLM("ollama", model=settings.ollama_model, base_url=settings.ollama_base_url)
    if p == "openrouter":
        return JsonLLM("openrouter", model=settings.chat_model, api_key=settings.openrouter_api_key,
                       base_url=settings.openrouter_base_url)
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")
