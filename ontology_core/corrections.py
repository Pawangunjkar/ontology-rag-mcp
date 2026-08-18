"""Runtime correction store: LLM-verify, embed, and upsert Solr docs."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from ontology_core.config import Settings, get_settings
from ontology_core.embeddings import Embedder
from ontology_core.llm import LLMClient
from ontology_core.solr.client import SolrClient

logger = logging.getLogger(__name__)

CORRECTION_CHUNK_TYPE = "correction"


def correction_id_for(question: str) -> str:
    digest = hashlib.sha256(question.strip().lower().encode("utf-8")).hexdigest()[:16]
    return f"correction-{digest}"


class CorrectionStore:
    def __init__(
        self,
        settings: Settings | None = None,
        solr: SolrClient | None = None,
        embedder: Embedder | None = None,
        llm: LLMClient | None = None,
    ):
        self.settings = settings or get_settings()
        self.solr = solr or SolrClient(self.settings)
        self.embedder = embedder or Embedder(self.settings)
        self.llm = llm or LLMClient(self.settings)
        self.collection = self.settings.serving_collection

    def apply(
        self,
        question: str,
        correct_answer: str,
        previous_answer: str = "",
        source_hit_id: str = "",
    ) -> dict:
        question = question.strip()
        correct_answer = correct_answer.strip()
        if not question or not correct_answer:
            return {
                "stored": False,
                "verified": False,
                "reason": "Both question and correct_answer are required.",
            }

        retrieved_context = ""
        if source_hit_id:
            source = self.solr.get_doc(self.collection, source_hit_id)
            if source:
                retrieved_context = (source.get("summary") or source.get("text") or "")[:2000]

        verdict = self.llm.verify_correction(
            question=question,
            previous_answer=previous_answer,
            proposed_correction=correct_answer,
            retrieved_context=retrieved_context,
        )
        if not verdict["verified"]:
            return {
                "stored": False,
                "verified": False,
                "id": correction_id_for(question),
                "reason": verdict["reason"],
                "canonical_answer": verdict.get("canonical_answer") or "",
            }

        self.solr.ensure_collections()
        self.solr.ensure_schema(self.collection, with_vectors=True)
        canonical = verdict["canonical_answer"]
        text = (
            f"Question: {question}\n"
            f"Corrected answer: {canonical}\n"
            f"Previous answer: {previous_answer or '(none)'}"
        )
        vector = self.embedder.embed_one(text)
        doc_id = correction_id_for(question)
        now = datetime.now(timezone.utc).isoformat()
        doc = {
            "id": doc_id,
            "chunkType": CORRECTION_CHUNK_TYPE,
            "text": text,
            "summary": canonical,
            "originalQuestion": question,
            "sourceHitId": source_hit_id or "",
            "module": "user-feedback",
            "className": "UserCorrection",
            "filePath": f"corrections/{doc_id}",
            "language": "en",
        }
        if any(v != 0.0 for v in vector):
            doc["embedding"] = vector

        self.solr.index_docs(self.collection, [doc], commit=True)
        logger.info("Stored verified correction %s", doc_id)
        return {
            "stored": True,
            "verified": True,
            "id": doc_id,
            "reason": verdict["reason"],
            "canonical_answer": canonical,
            "source_hit_id": source_hit_id or "",
            "updated_at": now,
        }

    def list_all(self, limit: int = 50) -> list[dict]:
        result = self.solr.search(
            self.collection,
            {
                "q": "*:*",
                "fq": f"chunkType:{CORRECTION_CHUNK_TYPE}",
                "rows": limit,
                "wt": "json",
            },
        )
        results = []
        for doc in result.get("response", {}).get("docs", []):
            results.append(
                {
                    "id": doc.get("id", ""),
                    "question": doc.get("originalQuestion") or "",
                    "canonical_answer": doc.get("summary") or "",
                    "source_hit_id": doc.get("sourceHitId") or "",
                }
            )
        return results

    def delete(self, doc_id: str) -> dict:
        doc_id = doc_id.strip()
        if not doc_id.startswith("correction-"):
            return {"deleted": False, "reason": "id must be a correction-* document."}
        existing = self.solr.get_doc(self.collection, doc_id)
        if not existing:
            return {"deleted": False, "reason": f"Correction not found: {doc_id}"}
        self.solr.delete_by_query(self.collection, f'id:"{doc_id}"')
        return {"deleted": True, "id": doc_id}

    def snapshot(self) -> list[dict]:
        """Fetch existing correction docs so ingest can restore them."""
        result = self.solr.search(
            self.collection,
            {
                "q": "*:*",
                "fq": f"chunkType:{CORRECTION_CHUNK_TYPE}",
                "rows": 10000,
                "wt": "json",
            },
        )
        docs = []
        for doc in result.get("response", {}).get("docs", []):
            cleaned = {k: v for k, v in doc.items() if not k.startswith("_")}
            docs.append(cleaned)
        return docs
