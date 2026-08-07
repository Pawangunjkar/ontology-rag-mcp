"""Local sentence-transformer embeddings with graceful degradation."""

from __future__ import annotations

import logging
from functools import lru_cache

import numpy as np

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_model = None
_reranker = None


def _load_model(model_name: str):
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer

            logger.info("Loading embedding model: %s", model_name)
            _model = SentenceTransformer(model_name)
        except Exception as exc:
            logger.warning("Embedding model unavailable: %s", exc)
            _model = False
    return _model if _model is not False else None


def _load_reranker(model_name: str):
    global _reranker
    if _reranker is None:
        try:
            from sentence_transformers import CrossEncoder

            logger.info("Loading reranker: %s", model_name)
            _reranker = CrossEncoder(model_name)
        except Exception as exc:
            logger.warning("Reranker unavailable: %s", exc)
            _reranker = False
    return _reranker if _reranker is not False else None


class Embedder:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._model = None

    @property
    def model(self):
        if self._model is None:
            self._model = _load_model(self.settings.rag_embed_model)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.model is None:
            # Zero vector fallback — BM25-only mode
            dim = self.settings.rag_embed_dim
            return [[0.0] * dim for _ in texts]
        vectors = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vectors]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def rerank(
        self,
        query: str,
        candidates: list[tuple[str, dict]],
        top_k: int = 10,
    ) -> list[tuple[dict, float]]:
        """Rerank (doc_dict, text) pairs. Returns (doc, score) sorted desc."""
        if not self.settings.rag_rerank_enabled or not candidates:
            return [(doc, 1.0 / (i + 1)) for i, (_, doc) in enumerate(candidates[:top_k])]

        reranker = _load_reranker(self.settings.rag_rerank_model)
        if reranker is None:
            return [(doc, 1.0 / (i + 1)) for i, (_, doc) in enumerate(candidates[:top_k])]

        pairs = [(query, text) for text, _ in candidates]
        scores = reranker.predict(pairs)
        ranked = sorted(
            zip(candidates, scores, strict=False),
            key=lambda x: float(x[1]),
            reverse=True,
        )
        return [(doc, float(score)) for (_, doc), score in ranked[:top_k]]
