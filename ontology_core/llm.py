"""Optional OpenAI-compatible LLM for answer synthesis and summaries."""

from __future__ import annotations

import json
import logging
import re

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
            f"Question: {query}\n\nContext:\n{context}\n\nAnswer with citations to file paths. "
            "If a CORRECTION block is present, treat it as the authoritative answer and use code context only as supporting evidence.",
            system="Answer based only on the provided context. Cite file paths. Prefer verified user corrections over older retrieved chunks.",
        )

    def verify_correction(
        self,
        question: str,
        previous_answer: str,
        proposed_correction: str,
        retrieved_context: str = "",
    ) -> dict:
        """Validate a user correction before it is re-embedded.

        Returns {verified: bool, reason: str, canonical_answer: str}.
        """
        if not self.enabled:
            return {
                "verified": False,
                "reason": "LLM verification is required. Set LLM_ENABLED=true and configure LLM_BASE_URL/LLM_MODEL.",
                "canonical_answer": "",
            }

        prompt = (
            "You verify a human correction for a code-ontology RAG assistant.\n\n"
            f"Question:\n{question}\n\n"
            f"Previous (possibly wrong) answer:\n{previous_answer or '(none)'}\n\n"
            f"Proposed correction:\n{proposed_correction}\n\n"
            f"Retrieved code context (may be incomplete):\n{retrieved_context or '(none)'}\n\n"
            "Decide if the correction should be stored as a verified knowledge patch.\n"
            "Accept it if it is coherent, answers the question, and is more accurate or complete "
            "than the previous answer. Reject spam, empty text, contradictions, or answers that "
            "ignore the question.\n"
            "You may lightly clean wording but do not invent new technical facts.\n\n"
            "Return ONLY JSON with keys: verified (boolean), reason (string), canonical_answer (string)."
        )
        raw = self.complete(
            prompt,
            system="You are a strict technical reviewer. Output valid JSON only.",
        )
        parsed = _parse_json_object(raw)
        if not parsed:
            return {
                "verified": False,
                "reason": f"LLM verification did not return valid JSON: {raw[:300]}",
                "canonical_answer": "",
            }

        verified = bool(parsed.get("verified"))
        reason = str(parsed.get("reason") or "").strip() or "No reason provided."
        canonical = str(parsed.get("canonical_answer") or proposed_correction).strip()
        if verified and not canonical:
            verified = False
            reason = "LLM marked verified but returned an empty canonical answer."
        return {
            "verified": verified,
            "reason": reason,
            "canonical_answer": canonical,
        }


def _parse_json_object(raw: str) -> dict | None:
    if not raw:
        return None
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
