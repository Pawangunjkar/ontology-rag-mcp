"""Hybrid retrieval: BM25 + kNN + RRF fusion, flow-aware enrichment."""

from __future__ import annotations

import logging
from collections import defaultdict

from ontology_core.config import Settings, get_settings
from ontology_core.embeddings import Embedder
from ontology_core.intent import QueryIntent, boost_fields_for_intent, classify_intent
from ontology_core.models import SearchHit, SearchResult
from ontology_core.solr.client import SolrClient

logger = logging.getLogger(__name__)

RRF_K = 60


def reciprocal_rank_fusion(
    ranked_lists: list[list[tuple[dict, float]]],
    k: int = RRF_K,
) -> list[tuple[dict, float]]:
    """Fuse multiple ranked lists using RRF."""
    scores: dict[str, float] = defaultdict(float)
    docs: dict[str, dict] = {}

    for ranked in ranked_lists:
        for rank, (doc, _) in enumerate(ranked, start=1):
            doc_id = doc.get("id", "")
            if not doc_id:
                continue
            scores[doc_id] += 1.0 / (k + rank)
            docs[doc_id] = doc

    fused = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return [(docs[doc_id], score) for doc_id, score in fused]


def _is_trivial(doc: dict) -> bool:
    if doc.get("chunkType") == "correction":
        return False
    text = (doc.get("text") or "").lower()
    name = (doc.get("className") or "").lower()
    trivial_names = ("getter", "setter", "tostring", "hashcode", "equals")
    return any(t in name for t in trivial_names) or (
        "public void set" in text and len(text) < 200
    )


def _apply_mmr(
    fused: list[tuple[dict, float]],
    k: int,
    lambda_param: float = 0.7,
) -> list[tuple[dict, float]]:
    """Cap chunks per class for diversity."""
    selected: list[tuple[dict, float]] = []
    class_counts: dict[str, int] = defaultdict(int)
    max_per_class = 2

    for doc, score in fused:
        cls = doc.get("fullyQualifiedName") or doc.get("className") or doc.get("id", "")
        if class_counts[cls] >= max_per_class:
            continue
        selected.append((doc, score))
        class_counts[cls] += 1
        if len(selected) >= k:
            break
    return selected or fused[:k]


def _build_context_block(hits: list[SearchHit]) -> str:
    parts = []
    for i, hit in enumerate(hits, 1):
        cite = hit.citation
        loc = ""
        if cite and cite.file_path:
            loc = f" [{cite.file_path}"
            if cite.start_line:
                loc += f":{cite.start_line}"
            loc += "]"
        prefix = "CORRECTION — " if hit.chunk_type == "correction" else ""
        parts.append(f"--- Result {i}{loc} ---\n{prefix}{hit.summary or hit.text[:500]}")
    return "\n\n".join(parts)


class Retriever:
    def __init__(
        self,
        settings: Settings | None = None,
        solr: SolrClient | None = None,
        embedder: Embedder | None = None,
    ):
        self.settings = settings or get_settings()
        self.solr = solr or SolrClient(self.settings)
        self.embedder = embedder or Embedder(self.settings)
        self.collection = self.settings.serving_collection

    def search(
        self,
        query: str,
        k: int = 10,
        mode: str = "hybrid",
    ) -> SearchResult:
        intent = classify_intent(query)
        boost = boost_fields_for_intent(intent)
        fetch_k = k * 3

        bm25 = self.solr.bm25_search(self.collection, query, rows=fetch_k, boost_fields=boost)

        knn: list[tuple[dict, float]] = []
        vector: list[float] = []
        if mode in ("hybrid", "semantic"):
            vector = self.embedder.embed_one(query)
            if any(v != 0.0 for v in vector):
                knn = self.solr.knn_search(self.collection, vector, k=fetch_k)

        if mode == "keyword":
            fused = bm25
        elif mode == "semantic" and knn:
            fused = knn
        else:
            fused = reciprocal_rank_fusion([bm25, knn] if knn else [bm25])

        # Down-rank trivial getters/setters
        fused = [(d, s) for d, s in fused if not _is_trivial(d)] or fused

        if self.settings.rag_mmr_enabled:
            fused = _apply_mmr(fused, k)
        else:
            fused = fused[:k]

        # Flow-doc seeding for vague flow questions
        if (
            self.settings.rag_flow_seed
            and intent == QueryIntent.FLOW
            and not any(d.get("chunkType") in ("flow", "endpoint") for d, _ in fused[:3])
        ):
            seeded = self._seed_flow_doc(query, vector if knn else self.embedder.embed_one(query))
            if seeded:
                fused = [seeded] + [x for x in fused if x[0].get("id") != seeded[0].get("id")]
                fused = fused[:k]

        # Call-graph fusion: splice collaborators from top hit
        if fused and intent in (QueryIntent.FLOW, QueryIntent.CLASS):
            fused = self._enrich_with_graph(fused, k)

        # Adaptive rerank
        if self.settings.rag_rerank_enabled and len(fused) > 1:
            top_score = fused[0][1]
            second_score = fused[1][1] if len(fused) > 1 else 0
            if top_score < second_score * 1.5:  # ambiguous — rerank
                candidates = [(d.get("text", ""), d) for d, _ in fused[:fetch_k]]
                reranked = self.embedder.rerank(query, candidates, top_k=k)
                fused = [(doc, score) for doc, score in reranked]

        # Prefer verified user corrections when they match this question
        fused = self._inject_corrections(
            query,
            vector or self.embedder.embed_one(query),
            fused,
            k,
        )

        hits = [SearchHit.from_solr_doc(doc, score) for doc, score in fused[:k]]
        return SearchResult(
            query=query,
            intent=intent.value,
            hits=hits,
            context_block=_build_context_block(hits),
            total=len(hits),
        )

    def _seed_flow_doc(
        self,
        query: str,
        vector: list[float],
    ) -> tuple[dict, float] | None:
        fq = 'chunkType:(flow OR endpoint)'
        knn = self.solr.knn_search(self.collection, vector, k=3, fq=fq)
        if knn:
            return knn[0]
        bm25 = self.solr.bm25_search(self.collection, query, rows=3, fq=fq)
        return bm25[0] if bm25 else None

    def _enrich_with_graph(
        self,
        fused: list[tuple[dict, float]],
        k: int,
    ) -> list[tuple[dict, float]]:
        top_doc = fused[0][0]
        calls_out = top_doc.get("callsOut") or []
        if not calls_out:
            return fused

        seen = {d.get("id") for d, _ in fused}
        extra: list[tuple[dict, float]] = []
        for symbol in calls_out[:5]:
            result = self.solr.search(
                self.collection,
                {
                    "q": f'fullyQualifiedName:"{symbol}" OR className:"{symbol.split(".")[-1]}"',
                    "rows": 1,
                    "wt": "json",
                },
            )
            docs = result.get("response", {}).get("docs", [])
            if docs and docs[0].get("id") not in seen:
                extra.append((docs[0], 0.01))
                seen.add(docs[0].get("id"))

        return (fused + extra)[: k + 3]

    def _inject_corrections(
        self,
        query: str,
        vector: list[float],
        fused: list[tuple[dict, float]],
        k: int,
    ) -> list[tuple[dict, float]]:
        fq = "chunkType:correction"
        matches: list[tuple[dict, float]] = []
        knn = self.solr.knn_search(self.collection, vector, k=5, fq=fq) if any(v != 0.0 for v in vector) else []
        bm25 = self.solr.bm25_search(
            self.collection,
            query,
            rows=5,
            fq=fq,
            boost_fields="originalQuestion^6 summary^4 text^2",
        )
        seen: set[str] = set()
        for doc, score in knn + bm25:
            doc_id = doc.get("id", "")
            if not doc_id or doc_id in seen:
                continue
            seen.add(doc_id)
            # Boost so corrections outrank ordinary code chunks
            matches.append((doc, score + 10.0))
        if not matches:
            return fused
        remaining = [(d, s) for d, s in fused if d.get("id") not in seen]
        return (matches + remaining)[:k]

    def find_endpoints(
        self,
        query: str = "",
        http_method: str = "",
        path_contains: str = "",
    ) -> list[SearchHit]:
        filters = ["chunkType:endpoint"]
        if http_method:
            filters.append(f'httpMethod:"{http_method.upper()}"')
        if path_contains:
            filters.append(f'route:*{path_contains}*')
        fq = " AND ".join(filters)
        q = query or "*:*"
        hits = self.solr.bm25_search(self.collection, q, rows=50, fq=fq)
        return [SearchHit.from_solr_doc(doc, score) for doc, score in hits]

    def get_flow(self, endpoint_or_class: str) -> SearchHit | None:
        # Try flow doc by name
        for field_query in (
            f'flowName:"{endpoint_or_class}"',
            f'route:"{endpoint_or_class}"',
            f'fullyQualifiedName:"{endpoint_or_class}"',
            f'className:"{endpoint_or_class}"',
        ):
            result = self.solr.search(
                self.collection,
                {"q": field_query, "fq": "chunkType:flow", "rows": 1, "wt": "json"},
            )
            docs = result.get("response", {}).get("docs", [])
            if docs:
                return SearchHit.from_solr_doc(docs[0])
        return None

    def get_edges(self, symbol: str, direction: str = "out") -> list[str]:
        field = "callsOut" if direction == "out" else "calledBy"
        result = self.solr.search(
            self.collection,
            {
                "q": f'fullyQualifiedName:"{symbol}" OR className:"{symbol}"',
                "rows": 5,
                "wt": "json",
            },
        )
        edges: list[str] = []
        for doc in result.get("response", {}).get("docs", []):
            edges.extend(doc.get(field, []) or [])
        return list(dict.fromkeys(edges))

    def get_class(self, name: str) -> SearchHit | None:
        result = self.solr.search(
            self.collection,
            {
                "q": f'fullyQualifiedName:"{name}" OR className:"{name}"',
                "fq": "chunkType:class",
                "rows": 1,
                "wt": "json",
            },
        )
        docs = result.get("response", {}).get("docs", [])
        return SearchHit.from_solr_doc(docs[0]) if docs else None

    def get_file(self, path: str) -> list[SearchHit]:
        result = self.solr.search(
            self.collection,
            {"q": f'filePath:"{path}"', "rows": 20, "wt": "json"},
        )
        return [
            SearchHit.from_solr_doc(doc)
            for doc in result.get("response", {}).get("docs", [])
        ]

    def list_services(self) -> list[SearchHit]:
        result = self.solr.search(
            self.collection,
            {
                "q": "*:*",
                "fq": 'chunkType:class AND annotations:Service',
                "rows": 100,
                "wt": "json",
            },
        )
        return [
            SearchHit.from_solr_doc(doc)
            for doc in result.get("response", {}).get("docs", [])
        ]

    def stats(self) -> dict:
        total = self.solr.doc_count(self.collection)
        by_type = self.solr.facet_counts(self.collection, "chunkType")
        modules = list(self.solr.facet_counts(self.collection, "module").keys())
        return {
            "product": self.settings.rag_product,
            "raw_collection": self.settings.raw_collection,
            "serving_collection": self.collection,
            "total_docs": total,
            "by_chunk_type": by_type,
            "modules": modules,
        }
