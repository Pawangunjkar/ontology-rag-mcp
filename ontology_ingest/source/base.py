"""Source provider interface and factory."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass
class RepoSpec:
    url: str
    branch: str = "main"
    name: str = ""
    subpath: str = ""


@dataclass
class FetchedRepo:
    spec: RepoSpec
    local_path: Path
    commit_sha: str
    previous_sha: str = ""


@dataclass
class ChangedFile:
    path: str
    action: str  # added | modified | deleted


class SourceProvider(ABC):
    @abstractmethod
    def fetch(self, spec: RepoSpec) -> FetchedRepo:
        ...

    @abstractmethod
    def list_changed_files(self, repo: FetchedRepo) -> list[ChangedFile]:
        ...


def get_source_provider(settings: Settings | None = None) -> SourceProvider:
    settings = settings or get_settings()
    if settings.source_provider == "github":
        from ontology_ingest.source.github_mcp import GitHubMCPProvider

        provider = GitHubMCPProvider(settings)
        if provider.available:
            logger.info("Using GitHub MCP source provider")
            return provider
        logger.warning("GitHub MCP unavailable; falling back to local git")
    from ontology_ingest.source.local_git import LocalGitProvider

    return LocalGitProvider(settings)
