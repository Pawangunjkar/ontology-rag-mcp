"""Optional OpenAI-compatible LLM for answer synthesis and summaries."""

from __future__ import annotations

import logging

import requests

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def enabled(self) -> bool:
        return self.settings.llm_enabled

    def complete(self, prompt: str, system: str = "") -> str:
        if not self.enabled:
            return ""

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"

        try:
            r = requests.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                json={
                    "model": self.settings.llm_model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": 1024,
                },
                headers=headers,
                timeout=120,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as exc:
            logger.warning("LLM call failed: %s", exc)
            return ""

    def summarize_endpoint(self, endpoint_text: str) -> str:
        return self.complete(
            f"Write a 2-sentence technical summary of this REST endpoint:\n\n{endpoint_text}",
            system="You are a Spring Boot architect. Be concise and factual.",
        )

    def synthesize_answer(self, query: str, context: str) -> str:
        if not self.enabled:
            return context
        return self.complete(
            f"Question: {query}\n\nContext:\n{context}\n\nAnswer with citations to file paths.",
            system="Answer based only on the provided context. Cite file paths.",
        )
