"""CLI entry point: ingest, serve, ask."""

from __future__ import annotations

import argparse
import logging
import sys

from ontology_core.config import get_settings
from ontology_core.llm import LLMClient
from ontology_core.mcp_server import create_mcp_server, print_mcp_config
from ontology_core.retrieval import Retriever
from ontology_ingest.pipeline import IngestPipeline, load_repos_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ontology-rag")


def cmd_ingest(args: argparse.Namespace) -> None:
    settings = get_settings()
    repos = None
    if args.repos:
        from ontology_ingest.source.base import RepoSpec

        repos = [RepoSpec(url=u.strip(), branch=args.branch or "main") for u in args.repos.split(",")]
    pipeline = IngestPipeline(settings)
    stats = pipeline.run(repos)
    print(f"Ingest complete: {stats}")


def cmd_serve(args: argparse.Namespace) -> None:
    settings = get_settings()
    mcp = create_mcp_server()
    host = settings.mcp_host
    port = settings.mcp_port

    print_mcp_config(
        "localhost" if host == "0.0.0.0" else host,
        port,
    )

    if settings.mcp_transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http", host=host, port=port)


def cmd_ask(args: argparse.Namespace) -> None:
    retriever = Retriever()
    llm = LLMClient()
    result = retriever.search(args.question, k=5)
    answer = llm.synthesize_answer(args.question, result.context_block)
    print(f"Intent: {result.intent}")
    print(f"\n{answer or result.context_block}")
    for hit in result.hits:
        cite = hit.citation
        loc = f"{cite.file_path}:{cite.start_line}" if cite and cite.file_path else hit.file_path
        print(f"  - [{hit.chunk_type}] {hit.summary[:80]} ({loc})")


def main() -> None:
    parser = argparse.ArgumentParser(description="ontology-rag-mcp CLI")
    sub = parser.add_subparsers(dest="command")

    ingest_p = sub.add_parser("ingest", help="Fetch, parse, index, embed")
    ingest_p.add_argument("--repos", help="Comma-separated GitHub URLs")
    ingest_p.add_argument("--branch", default="main")

    sub.add_parser("serve", help="Start MCP server")

    ask_p = sub.add_parser("ask", help="One-shot RAG query")
    ask_p.add_argument("question")

    args = parser.parse_args()
    if args.command == "ingest":
        cmd_ingest(args)
    elif args.command == "serve":
        cmd_serve(args)
    elif args.command == "ask":
        cmd_ask(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
