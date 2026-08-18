"""Embed raw Solr docs into serving collection with vectors."""

from __future__ import annotations

import logging

from ontology_core.config import Settings, get_settings
from ontology_core.embeddings import Embedder
from ontology_core.solr.client import SolrClient

logger = logging.getLogger(__name__)


class EmbedPipeline:
    def __init__(
        self,
        settings: Settings | None = None,
        solr: SolrClient | None = None,
        embedder: Embedder | None = None,
    ):
        self.settings = settings or get_settings()
        self.solr = solr or SolrClient(self.settings)
        self.embedder = embedder or Embedder(self.settings)

    def run(self, doc_ids: list[str] | None = None) -> dict:
        raw = self.settings.raw_collection
        serving = self.settings.serving_collection

        docs = self.solr.copy_raw_to_serving(doc_ids)
        corrections: list[dict] = []
        try:
            from ontology_core.corrections import CorrectionStore

            corrections = CorrectionStore(self.settings, self.solr, self.embedder).snapshot()
        except Exception as exc:
            logger.warning("Could not snapshot corrections before embed: %s", exc)

        if not docs:
            logger.info("No docs to embed")
            if corrections:
                self.solr.index_docs(serving, corrections)
            return {"embedded": 0, "corrections_restored": len(corrections)}

        logger.info("Embedding %d documents", len(docs))
        texts = [d.get("text", d.get("summary", "")) for d in docs]
        vectors = self.embedder.embed(texts)

        serving_docs = []
        for doc, vector in zip(docs, vectors, strict=False):
            serving_doc = {k: v for k, v in doc.items() if not k.startswith("_")}
            if any(v != 0.0 for v in vector):
                serving_doc["embedding"] = vector
            serving_docs.append(serving_doc)

        batch_size = 50
        for i in range(0, len(serving_docs), batch_size):
            self.solr.index_docs(serving, serving_docs[i : i + batch_size], commit=False)
        self.solr.commit(serving)

        if corrections:
            self.solr.index_docs(serving, corrections, commit=True)
            logger.info("Restored %d user corrections after embed", len(corrections))

        # Optional LLM summaries
        if self.settings.llm_enabled:
            self._generate_summaries(serving_docs)

        return {"embedded": len(serving_docs), "corrections_restored": len(corrections)}

    def _generate_summaries(self, docs: list[dict]) -> None:
        from ontology_core.llm import LLMClient

        llm = LLMClient(self.settings)
        summary_docs = []
        for doc in docs:
            if doc.get("chunkType") == "endpoint":
                summary = llm.summarize_endpoint(doc.get("text", ""))
                if summary:
                    summary_docs.append({
                        **doc,
                        "id": f"{doc['id']}-summary",
                        "chunkType": "document",
                        "text": summary,
                        "summary": summary,
                    })
        if summary_docs:
            texts = [d["text"] for d in summary_docs]
            vectors = self.embedder.embed(texts)
            for d, v in zip(summary_docs, vectors, strict=False):
                if any(x != 0.0 for x in v):
                    d["embedding"] = v
            self.solr.index_docs(self.settings.serving_collection, summary_docs)
