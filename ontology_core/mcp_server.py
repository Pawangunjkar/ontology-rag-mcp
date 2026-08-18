"""FastMCP server exposing ontology RAG tools."""

from __future__ import annotations

import json
import logging

from mcp.server.fastmcp import FastMCP

from ontology_core.config import get_settings
from ontology_core.corrections import CorrectionStore
from ontology_core.llm import LLMClient
from ontology_core.models import EndpointInfo, FlowResult, FlowStep, IndexStats, SearchResult
from ontology_core.retrieval import Retriever
from ontology_ingest.ontology.flow_builder import flow_to_mermaid

logger = logging.getLogger(__name__)


def create_mcp_server() -> FastMCP:
    settings = get_settings()
    mcp = FastMCP("ontology-rag")
    retriever = Retriever(settings)
    llm = LLMClient(settings)
    corrections = CorrectionStore(settings, retriever.solr, retriever.embedder, llm)

    @mcp.tool()
    def rag_search(query: str, k: int = 10, mode: str = "hybrid") -> dict:
        """Hybrid semantic+keyword search with citations."""
        result: SearchResult = retriever.search(query, k=k, mode=mode)
        answer = llm.synthesize_answer(query, result.context_block)
        return {
            "query": result.query,
            "intent": result.intent,
            "total": result.total,
            "hits": [h.model_dump() for h in result.hits],
            "context_block": result.context_block,
            "answer": answer or result.context_block,
        }

    @mcp.tool()
    def find_rest_endpoints(
        query: str = "",
        http_method: str = "",
        path_contains: str = "",
    ) -> list[dict]:
        """List REST endpoints with method, route, controller#method."""
        hits = retriever.find_endpoints(query, http_method, path_contains)
        return [
            EndpointInfo(
                http_method=h.http_method,
                route=h.route,
                controller=h.class_name,
                method_name=h.fully_qualified_name.split("#")[-1] if "#" in h.fully_qualified_name else "",
                flow_name=h.flow_name,
                module=h.module,
            ).model_dump()
            for h in hits
        ]

    @mcp.tool()
    def flow_of(endpoint_or_class: str) -> dict:
        """Return ordered request flow + Mermaid sequence diagram."""
        hit = retriever.get_flow(endpoint_or_class)
        if not hit:
            # Try search fallback
            results = retriever.search(f"flow {endpoint_or_class}", k=1)
            hit = results.hits[0] if results.hits else None
        if not hit:
            return {"error": f"No flow found for: {endpoint_or_class}"}

        text = hit.text or ""
        steps = []
        for line in text.splitlines():
            if line.strip().startswith(tuple(str(i) for i in range(1, 20))):
                parts = line.split("]", 1)
                if len(parts) == 2:
                    layer_part = parts[0].split("[")[-1] if "[" in parts[0] else "unknown"
                    symbol = parts[1].strip().split("—")[0].strip()
                    steps.append(FlowStep(order=len(steps) + 1, layer=layer_part, symbol=symbol))

        mermaid = ""
        if "Mermaid:" in text:
            mermaid = text.split("Mermaid:")[-1].strip()

        return FlowResult(
            name=hit.flow_name or endpoint_or_class,
            endpoint=hit.route,
            http_method=hit.http_method,
            steps=steps,
            mermaid=mermaid,
            cross_service=hit.calls_out,
        ).model_dump()

    @mcp.tool()
    def callers_of(class_or_method: str) -> list[str]:
        """Inbound call edges (who calls this class/method)."""
        return retriever.get_edges(class_or_method, direction="in")

    @mcp.tool()
    def uses_of(class_or_method: str) -> list[str]:
        """Outbound call edges (what this class/method calls)."""
        return retriever.get_edges(class_or_method, direction="out")

    @mcp.tool()
    def find_services(query: str = "") -> list[dict]:
        """List @Service beans and summaries."""
        if query:
            results = retriever.search(f"service {query}", k=20)
            return [h.model_dump() for h in results.hits if "Service" in h.class_name]
        return [h.model_dump() for h in retriever.list_services()]

    @mcp.tool()
    def get_class(name: str) -> dict:
        """Fetch a specific class by name or FQN."""
        hit = retriever.get_class(name)
        return hit.model_dump() if hit else {"error": f"Class not found: {name}"}

    @mcp.tool()
    def get_file(path: str) -> list[dict]:
        """Fetch all indexed chunks for a file path."""
        return [h.model_dump() for h in retriever.get_file(path)]

    @mcp.tool()
    def list_services() -> list[dict]:
        """Inventory of @Service beans."""
        return [h.model_dump() for h in retriever.list_services()]

    @mcp.tool()
    def stats() -> dict:
        """Index statistics."""
        return IndexStats(**retriever.stats()).model_dump()

    @mcp.tool()
    def correct_answer(
        question: str,
        correct_answer: str,
        previous_answer: str = "",
        source_hit_id: str = "",
    ) -> dict:
        """Verify a user correction with the LLM, then re-embed it into Solr.

        Use this when rag_search answered incorrectly. The LLM must accept the
        correction before it is stored. On later questions, verified corrections
        are ranked above ordinary code chunks.
        """
        return corrections.apply(
            question=question,
            correct_answer=correct_answer,
            previous_answer=previous_answer,
            source_hit_id=source_hit_id,
        )

    @mcp.tool()
    def list_corrections() -> list[dict]:
        """List verified user corrections stored in the serving index."""
        return corrections.list_all()

    @mcp.tool()
    def delete_correction(correction_id: str) -> dict:
        """Remove a stored correction by id (correction-...)."""
        return corrections.delete(correction_id)

    return mcp


def print_mcp_config(host: str, port: int) -> None:
    config = {"ontology-rag": {"url": f"http://{host}:{port}/mcp"}}
    print("\n--- Paste into mcp.json ---")
    print(json.dumps(config, indent=2))
    print("---\n")
