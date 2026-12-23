"""Shared configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Providers
    source_provider: Literal["local", "github"] = "local"
    orchestrator: Literal["local", "jenkins"] = "local"
    deploy_provider: Literal["docker", "ssh"] = "docker"

    # Solr
    solr_base_url: str = "http://localhost:8983/solr"
    rag_product: str = "default"
    rag_collection: str = ""

    # Embeddings
    rag_embed_model: str = "BAAI/bge-small-en-v1.5"
    rag_embed_dim: int = 384
    rag_rerank_enabled: bool = False
    rag_rerank_model: str = "BAAI/bge-reranker-base"

    # Feature flags
    rag_method_level: bool = False
    rag_flow_seed: bool = True
    rag_mmr_enabled: bool = True
    rag_skip_patterns: str = (
        "target/,build/,.git/,node_modules/,*.class,*.jar,/test/,generated-sources/"
    )

    # LLM (optional)
    llm_enabled: bool = False
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "llama3"
    llm_api_key: str = ""

    # MCP
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8765
    mcp_transport: Literal["streamable-http", "stdio"] = "streamable-http"

    # Ingestion
    ingest_cache_dir: str = "./.ingest-cache"
    repos_config: str = "repos.yml"
    github_token: str = ""

    # SSH deploy
    ssh_host: str = ""
    ssh_username: str = ""
    ssh_password: str = ""
    ssh_key_path: str = ""
    ssh_port: int = 22

    # Jenkins
    jenkins_url: str = ""
    jenkins_user: str = ""
    jenkins_token: str = ""
    jenkins_job_name: str = "ontology-rag-onboard"

    @property
    def raw_collection(self) -> str:
        return f"{self.rag_product}-raw"

    @property
    def serving_collection(self) -> str:
        return self.rag_collection or f"{self.rag_product}-rag"

    @property
    def skip_patterns(self) -> list[str]:
        return [p.strip() for p in self.rag_skip_patterns.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
