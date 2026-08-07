"""End-to-end ingest pipeline: fetch -> parse -> index -> embed."""

from __future__ import annotations

import logging
from pathlib import Path

import yaml

from ontology_core.config import Settings, get_settings
from ontology_core.solr.client import SolrClient
from ontology_ingest.chunker import (
    class_to_doc,
    config_to_doc,
    document_to_doc,
    endpoint_to_doc,
    enrich_with_graph,
    flow_to_doc,
    method_to_doc,
    should_skip,
)
from ontology_ingest.ontology.flow_builder import build_call_graph, trace_flow
from ontology_ingest.parser.java_parser import parse_config_file, parse_java_file, parse_markdown
from ontology_ingest.source.base import RepoSpec, get_source_provider

logger = logging.getLogger(__name__)

JAVA_EXTENSIONS = {".java"}
CONFIG_NAMES = {"application.yml", "application.yaml", "application.properties"}
DOC_EXTENSIONS = {".md", ".markdown"}


def load_repos_config(path: str) -> list[RepoSpec]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    specs = []
    for entry in data.get("repos", []):
        specs.append(
            RepoSpec(
                url=entry["url"],
                branch=entry.get("branch", "main"),
                name=entry.get("name", ""),
                subpath=entry.get("subpath", ""),
            )
        )
    return specs


class IngestPipeline:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.source = get_source_provider(self.settings)
        self.solr = SolrClient(self.settings)

    def run(self, repos: list[RepoSpec] | None = None) -> dict:
        repos = repos or load_repos_config(self.settings.repos_config)
        raw_col, serving_col = self.solr.ensure_collections()

        all_docs: list[dict] = []
        stats = {"repos": 0, "files": 0, "docs": 0, "incremental": False}

        for spec in repos:
            module = spec.name or spec.url.split("/")[-1].replace(".git", "")
            logger.info("=== Ingesting %s ===", module)
            fetched = self.source.fetch(spec)
            stats["repos"] += 1

            changed = self.source.list_changed_files(fetched)
            stats["incremental"] = bool(changed) and bool(fetched.previous_sha)

            if stats["incremental"] and changed:
                logger.info("Incremental: %d changed files", len(changed))
                changed_paths = {c.path for c in changed if c.action != "deleted"}
                files = [fetched.local_path / p for p in changed_paths]
            else:
                files = list(self._walk_files(fetched.local_path))

            docs, file_count = self._process_files(
                files, module, fetched.commit_sha, spec.url
            )
            stats["files"] += file_count
            stats["docs"] += len(docs)
            all_docs.extend(docs)

        if all_docs:
            logger.info("Indexing %d documents into %s", len(all_docs), raw_col)
            batch_size = 100
            for i in range(0, len(all_docs), batch_size):
                self.solr.index_docs(raw_col, all_docs[i : i + batch_size], commit=False)
            self.solr.commit(raw_col)

        # Embed into serving collection
        from ontology_ingest.embed_pipeline import EmbedPipeline

        embed_stats = EmbedPipeline(self.settings, self.solr).run()
        stats.update(embed_stats)

        logger.info("Ingest complete: %s", stats)
        return stats

    def _walk_files(self, root: Path):
        for path in root.rglob("*"):
            if path.is_file() and not should_skip(path, self.settings.skip_patterns):
                yield path

    def _process_files(
        self,
        files: list[Path],
        module: str,
        commit_sha: str,
        repo_url: str,
    ) -> tuple[list[dict], int]:
        all_classes: dict = {}
        docs: list[dict] = []
        file_count = 0

        # Pass 1: parse Java classes
        for path in files:
            if path.suffix not in JAVA_EXTENSIONS:
                continue
            file_count += 1
            cls = parse_java_file(path, module)
            if cls:
                all_classes[cls.fqn] = cls
                docs.append(class_to_doc(cls, module, commit_sha, repo_url))
                if self.settings.rag_method_level:
                    for m in cls.methods:
                        docs.append(method_to_doc(cls, m, module, commit_sha, repo_url))

        # Pass 2: build graph + flows
        graph = build_call_graph(all_classes)
        for cls in all_classes.values():
            if cls.is_controller:
                for method in cls.methods:
                    if method.http_method:
                        flow = trace_flow(cls, method, all_classes)
                        flow_name = flow.flow_name
                        docs.append(endpoint_to_doc(cls, method, module, commit_sha, repo_url, flow_name))
                        docs.append(flow_to_doc(flow, module, commit_sha, repo_url))

        docs = enrich_with_graph(docs, graph)

        # Pass 3: config + docs
        for path in files:
            if path.name in CONFIG_NAMES or path.suffix in (".yml", ".yaml", ".properties"):
                file_count += 1
                parsed = parse_config_file(path)
                docs.append(config_to_doc(parsed, module, commit_sha, repo_url))
            elif path.suffix in DOC_EXTENSIONS:
                file_count += 1
                parsed = parse_markdown(path)
                docs.append(document_to_doc(parsed, module, commit_sha, repo_url))

        return docs, file_count
