"""Convert parsed artifacts into Solr documents."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ontology_core.config import Settings, get_settings
from ontology_ingest.ontology.flow_builder import EndpointFlow, flow_to_mermaid
from ontology_ingest.parser.java_parser import ClassInfo, MethodInfo


def _doc_id(*parts: str) -> str:
    return hashlib.sha256(":".join(parts).encode()).hexdigest()[:32]


def should_skip(path: Path, skip_patterns: list[str]) -> bool:
    path_str = str(path).replace("\\", "/")
    for pattern in skip_patterns:
        if pattern.startswith("*"):
            if path_str.endswith(pattern[1:]):
                return True
        elif pattern.endswith("/"):
            if f"/{pattern}" in f"/{path_str}/" or path_str.startswith(pattern):
                return True
        elif pattern in path_str:
            return True
    return False


def class_to_doc(cls: ClassInfo, module: str, commit_sha: str, repo_url: str) -> dict[str, Any]:
    text_parts = [
        f"package {cls.package}",
        f"class {cls.name}",
        f"annotations: {', '.join(cls.annotations)}",
        f"dependencies: {', '.join(cls.dependencies)}",
    ]
    for m in cls.methods:
        text_parts.append(f"  {m.signature} // {m.summary}")

    return {
        "id": _doc_id(module, cls.fqn, "class"),
        "chunkType": "class",
        "text": "\n".join(text_parts),
        "summary": f"{cls.fqn} — {', '.join(cls.annotations)} with {len(cls.methods)} methods",
        "className": cls.name,
        "fullyQualifiedName": cls.fqn,
        "packageName": cls.package,
        "module": module,
        "filePath": cls.file_path,
        "language": "java",
        "annotations": cls.annotations,
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def method_to_doc(
    cls: ClassInfo,
    method: MethodInfo,
    module: str,
    commit_sha: str,
    repo_url: str,
) -> dict[str, Any]:
    return {
        "id": _doc_id(module, cls.fqn, method.name, "method"),
        "chunkType": "method",
        "text": f"{method.signature}\n{method.summary}\nCalls: {', '.join(method.calls)}",
        "summary": method.summary,
        "className": cls.name,
        "fullyQualifiedName": f"{cls.fqn}#{method.name}",
        "packageName": cls.package,
        "module": module,
        "filePath": cls.file_path,
        "language": "java",
        "annotations": method.annotations,
        "httpMethod": method.http_method,
        "route": method.route,
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def endpoint_to_doc(
    cls: ClassInfo,
    method: MethodInfo,
    module: str,
    commit_sha: str,
    repo_url: str,
    flow_name: str = "",
) -> dict[str, Any]:
    return {
        "id": _doc_id(module, method.http_method, method.route, "endpoint"),
        "chunkType": "endpoint",
        "text": f"{method.http_method} {method.route}\n{cls.fqn}#{method.name}\n{method.signature}",
        "summary": f"{method.http_method} {method.route} handled by {cls.name}#{method.name}",
        "className": cls.name,
        "fullyQualifiedName": f"{cls.fqn}#{method.name}",
        "packageName": cls.package,
        "module": module,
        "filePath": cls.file_path,
        "language": "java",
        "annotations": method.annotations,
        "httpMethod": method.http_method,
        "route": method.route,
        "flowName": flow_name or f"{method.http_method} {method.route}",
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def flow_to_doc(flow: EndpointFlow, module: str, commit_sha: str, repo_url: str) -> dict[str, Any]:
    mermaid = flow_to_mermaid(flow)
    steps_text = "\n".join(f"{s.order}. [{s.layer}] {s.symbol} — {s.description}" for s in flow.steps)
    return {
        "id": _doc_id(module, flow.flow_name, "flow"),
        "chunkType": "flow",
        "text": f"Flow: {flow.flow_name}\n{steps_text}\n\nMermaid:\n{mermaid}",
        "summary": f"Request flow for {flow.http_method} {flow.route}: {' -> '.join(s.symbol for s in flow.steps)}",
        "className": flow.controller_fqn.split(".")[-1],
        "fullyQualifiedName": flow.controller_fqn,
        "module": module,
        "httpMethod": flow.http_method,
        "route": flow.route,
        "flowName": flow.flow_name,
        "dependsOn": flow.cross_service,
        "language": "java",
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def config_to_doc(parsed: dict[str, Any], module: str, commit_sha: str, repo_url: str) -> dict[str, Any]:
    path = parsed["file_path"]
    return {
        "id": _doc_id(module, path, "config"),
        "chunkType": "config",
        "text": parsed["text"],
        "summary": f"Configuration file {Path(path).name}",
        "filePath": path,
        "module": module,
        "language": parsed.get("language", "yaml"),
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def document_to_doc(parsed: dict[str, Any], module: str, commit_sha: str, repo_url: str) -> dict[str, Any]:
    path = parsed["file_path"]
    # Link docs to mentioned class names (simple heuristic)
    class_mentions = re.findall(r"\b([A-Z][a-zA-Z0-9]+(?:Service|Controller|Repository))\b", parsed["text"])
    return {
        "id": _doc_id(module, path, "document"),
        "chunkType": "document",
        "text": parsed["text"],
        "summary": f"Documentation: {Path(path).name}",
        "filePath": path,
        "module": module,
        "language": "markdown",
        "dependsOn": list(set(class_mentions)),
        "commitSha": commit_sha,
        "repoUrl": repo_url,
    }


def enrich_with_graph(docs: list[dict[str, Any]], graph: dict[str, dict[str, list[str]]]) -> list[dict[str, Any]]:
    for doc in docs:
        fqn = doc.get("fullyQualifiedName", "").split("#")[0]
        if fqn in graph:
            doc["callsOut"] = graph[fqn]["callsOut"]
            doc["calledBy"] = graph[fqn]["calledBy"]
    return docs
