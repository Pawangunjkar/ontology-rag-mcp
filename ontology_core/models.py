"""Pydantic DTOs shared across ingest, retrieval, and MCP tools."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Citation(BaseModel):
    file_path: str
    start_line: int | None = None
    end_line: int | None = None
    fqn: str | None = None
    chunk_type: str | None = None


class SearchHit(BaseModel):
    id: str
    score: float
    chunk_type: str
    text: str
    summary: str = ""
    class_name: str = ""
    fully_qualified_name: str = ""
    file_path: str = ""
    start_line: int | None = None
    end_line: int | None = None
    http_method: str = ""
    route: str = ""
    flow_name: str = ""
    calls_out: list[str] = Field(default_factory=list)
    called_by: list[str] = Field(default_factory=list)
    module: str = ""
    citation: Citation | None = None

    @classmethod
    def from_solr_doc(cls, doc: dict[str, Any], score: float = 0.0) -> SearchHit:
        citation = Citation(
            file_path=doc.get("filePath", ""),
            start_line=doc.get("startLine"),
            end_line=doc.get("endLine"),
            fqn=doc.get("fullyQualifiedName"),
            chunk_type=doc.get("chunkType"),
        )
        return cls(
            id=doc.get("id", ""),
            score=score,
            chunk_type=doc.get("chunkType", ""),
            text=doc.get("text", ""),
            summary=doc.get("summary", ""),
            class_name=doc.get("className", ""),
            fully_qualified_name=doc.get("fullyQualifiedName", ""),
            file_path=doc.get("filePath", ""),
            start_line=doc.get("startLine"),
            end_line=doc.get("endLine"),
            http_method=doc.get("httpMethod", ""),
            route=doc.get("route", ""),
            flow_name=doc.get("flowName", ""),
            calls_out=doc.get("callsOut", []) or [],
            called_by=doc.get("calledBy", []) or [],
            module=doc.get("module", ""),
            citation=citation,
        )


class SearchResult(BaseModel):
    query: str
    intent: str
    hits: list[SearchHit]
    context_block: str
    total: int


class EndpointInfo(BaseModel):
    http_method: str
    route: str
    controller: str
    method_name: str
    request_type: str = ""
    response_type: str = ""
    flow_name: str = ""
    module: str = ""


class FlowStep(BaseModel):
    order: int
    layer: str  # controller | service | repository | external
    symbol: str
    description: str = ""


class FlowResult(BaseModel):
    name: str
    endpoint: str = ""
    http_method: str = ""
    steps: list[FlowStep]
    mermaid: str
    cross_service: list[str] = Field(default_factory=list)


class GraphEdge(BaseModel):
    source: str
    target: str
    edge_type: str = "calls"


class IndexStats(BaseModel):
    product: str
    raw_collection: str
    serving_collection: str
    total_docs: int
    by_chunk_type: dict[str, int]
    modules: list[str]
