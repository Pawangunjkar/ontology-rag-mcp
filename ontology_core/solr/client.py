"""Solr 9 client: collection management, indexing, hybrid search."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import requests

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)

SCHEMA_FIELDS = [
    {"name": "id", "type": "string", "indexed": True, "stored": True, "required": True},
    {"name": "chunkType", "type": "string", "indexed": True, "stored": True},
    {"name": "text", "type": "text_general", "indexed": True, "stored": True},
    {"name": "summary", "type": "text_general", "indexed": True, "stored": True},
    {"name": "className", "type": "string", "indexed": True, "stored": True},
    {"name": "fullyQualifiedName", "type": "string", "indexed": True, "stored": True},
    {"name": "packageName", "type": "string", "indexed": True, "stored": True},
    {"name": "module", "type": "string", "indexed": True, "stored": True},
    {"name": "filePath", "type": "string", "indexed": True, "stored": True},
    {"name": "startLine", "type": "pint", "indexed": True, "stored": True},
    {"name": "endLine", "type": "pint", "indexed": True, "stored": True},
    {"name": "language", "type": "string", "indexed": True, "stored": True},
    {"name": "annotations", "type": "strings", "indexed": True, "stored": True, "multiValued": True},
    {"name": "httpMethod", "type": "string", "indexed": True, "stored": True},
    {"name": "route", "type": "string", "indexed": True, "stored": True},
    {"name": "callsOut", "type": "strings", "indexed": True, "stored": True, "multiValued": True},
    {"name": "calledBy", "type": "strings", "indexed": True, "stored": True, "multiValued": True},
    {"name": "flowName", "type": "string", "indexed": True, "stored": True},
    {"name": "dependsOn", "type": "strings", "indexed": True, "stored": True, "multiValued": True},
    {"name": "commitSha", "type": "string", "indexed": True, "stored": True},
    {"name": "repoUrl", "type": "string", "indexed": True, "stored": True},
    {"name": "sourceHitId", "type": "string", "indexed": True, "stored": True},
    {"name": "originalQuestion", "type": "text_general", "indexed": True, "stored": True},
    {"name": "_version_", "type": "plong", "indexed": False, "stored": False},
]

VECTOR_FIELD = {
    "name": "embedding",
    "type": "knn_vector",
    "indexed": True,
    "stored": True,
    "dimension": 384,
    "similarityFunction": "cosine",
}


class SolrClient:
    """Thin wrapper around Solr 9 REST API."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.solr_base_url.rstrip("/")

    def _url(self, collection: str, path: str) -> str:
        return f"{self.base_url}/{collection}/{path}"

    def wait_ready(self, timeout: int = 120) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                r = requests.get(f"{self.base_url}/admin/info/system", timeout=5)
                if r.status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(2)
        raise TimeoutError(f"Solr not ready at {self.base_url} after {timeout}s")

    def collection_exists(self, name: str) -> bool:
        r = requests.get(
            f"{self.base_url}/admin/collections",
            params={"action": "LIST"},
            timeout=30,
        )
        r.raise_for_status()
        return name in r.json().get("collections", [])

    def create_collection(self, name: str, with_vectors: bool = False, num_shards: int = 1) -> None:
        if self.collection_exists(name):
            logger.info("Collection %s already exists", name)
            return

        config = "ontology_rag" if with_vectors else "_default"
        r = requests.get(
            f"{self.base_url}/admin/collections",
            params={
                "action": "CREATE",
                "name": name,
                "numShards": num_shards,
                "collection.configName": config,
            },
            timeout=60,
        )
        if r.status_code != 200:
            # Fallback: create with _default then patch schema
            r = requests.get(
                f"{self.base_url}/admin/collections",
                params={
                    "action": "CREATE",
                    "name": name,
                    "numShards": num_shards,
                    "collection.configName": "_default",
                },
                timeout=60,
            )
        r.raise_for_status()
        self._ensure_schema(name, with_vectors=with_vectors)
        logger.info("Created collection %s (vectors=%s)", name, with_vectors)

    def _ensure_schema(self, collection: str, with_vectors: bool = False) -> None:
        for field in SCHEMA_FIELDS:
            self._add_field(collection, field)
        if with_vectors:
            self._add_field(collection, VECTOR_FIELD)

    def _add_field(self, collection: str, field_def: dict[str, Any]) -> None:
        payload = {"add-field": field_def}
        try:
            r = requests.post(
                self._url(collection, "schema"),
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            if r.status_code == 200:
                return
            # Field may already exist
            if "already exists" in r.text.lower():
                return
        except requests.RequestException as exc:
            logger.debug("Schema field add skipped: %s", exc)

    def index_docs(self, collection: str, docs: list[dict[str, Any]], commit: bool = True) -> int:
        if not docs:
            return 0
        r = requests.post(
            self._url(collection, "update"),
            json=docs,
            headers={"Content-Type": "application/json"},
            timeout=120,
        )
        r.raise_for_status()
        if commit:
            self.commit(collection)
        return len(docs)

    def commit(self, collection: str) -> None:
        requests.get(self._url(collection, "update"), params={"commit": "true"}, timeout=60)

    def delete_by_query(self, collection: str, query: str) -> None:
        requests.post(
            self._url(collection, "update"),
            json={"delete": {"query": query}},
            headers={"Content-Type": "application/json"},
            timeout=60,
        ).raise_for_status()
        self.commit(collection)

    def search(
        self,
        collection: str,
        params: dict[str, Any],
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = self._url(collection, "select")
        if body:
            r = requests.post(url, json=body, params=params, timeout=60)
        else:
            r = requests.get(url, params=params, timeout=60)
        r.raise_for_status()
        return r.json()

    def bm25_search(
        self,
        collection: str,
        query: str,
        rows: int = 20,
        fq: str | None = None,
        boost_fields: str | None = None,
    ) -> list[tuple[dict[str, Any], float]]:
        qf = boost_fields or "className^3 summary^2 text route^4 fullyQualifiedName^3"
        params: dict[str, Any] = {
            "q": query,
            "defType": "edismax",
            "qf": qf,
            "rows": rows,
            "wt": "json",
        }
        if fq:
            params["fq"] = fq
        result = self.search(collection, params)
        return [
            (doc, doc.get("score", 0.0))
            for doc in result.get("response", {}).get("docs", [])
        ]

    def knn_search(
        self,
        collection: str,
        vector: list[float],
        k: int = 20,
        fq: str | None = None,
    ) -> list[tuple[dict[str, Any], float]]:
        knn_query = {"knn": {"f": "embedding", "topK": k, "queryVector": vector}}
        params: dict[str, Any] = {"q": "*:*", "rows": k, "wt": "json"}
        if fq:
            params["fq"] = fq
        body = {"query": knn_query}
        try:
            result = self.search(collection, params, body=body)
            return [
                (doc, doc.get("score", 0.0))
                for doc in result.get("response", {}).get("docs", [])
            ]
        except requests.HTTPError:
            # Collection may lack vectors yet — degrade gracefully
            logger.warning("kNN search failed; collection may lack embedding field")
            return []

    def get_doc(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        result = self.search(
            collection,
            {"q": f'id:"{doc_id}"', "rows": 1, "wt": "json"},
        )
        docs = result.get("response", {}).get("docs", [])
        return docs[0] if docs else None

    def facet_counts(self, collection: str, field: str) -> dict[str, int]:
        result = self.search(
            collection,
            {
                "q": "*:*",
                "rows": 0,
                "facet": "true",
                "facet.field": field,
                "wt": "json",
            },
        )
        facets = result.get("facet_counts", {}).get("facet_fields", {}).get(field, [])
        counts: dict[str, int] = {}
        for i in range(0, len(facets), 2):
            if i + 1 < len(facets):
                counts[facets[i]] = facets[i + 1]
        return counts

    def doc_count(self, collection: str) -> int:
        result = self.search(collection, {"q": "*:*", "rows": 0, "wt": "json"})
        return result.get("response", {}).get("numFound", 0)

    def ensure_collections(self) -> tuple[str, str]:
        """Create raw + serving collections if missing."""
        self.wait_ready()
        raw = self.settings.raw_collection
        serving = self.settings.serving_collection
        self.create_collection(raw, with_vectors=False)
        self.create_collection(serving, with_vectors=True)
        return raw, serving

    def ensure_schema(self, collection: str, with_vectors: bool = False) -> None:
        """Add missing fields (safe to call on existing collections)."""
        self._ensure_schema(collection, with_vectors=with_vectors)

    def copy_raw_to_serving(self, doc_ids: list[str] | None = None) -> list[dict[str, Any]]:
        """Fetch docs from raw collection for embedding pipeline."""
        q = "*:*" if not doc_ids else " OR ".join(f'id:"{d}"' for d in doc_ids)
        result = self.search(
            self.settings.raw_collection,
            {"q": q, "rows": 10000, "wt": "json"},
        )
        return result.get("response", {}).get("docs", [])
