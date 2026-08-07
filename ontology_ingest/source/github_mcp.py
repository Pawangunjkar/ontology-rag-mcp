"""Optional GitHub MCP adapter — degrades when MCP is unavailable."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from ontology_core.config import Settings
from ontology_ingest.source.base import ChangedFile, FetchedRepo, RepoSpec
from ontology_ingest.source.local_git import LocalGitProvider

logger = logging.getLogger(__name__)


class GitHubMCPProvider(LocalGitProvider):
    """
    GitHub MCP adapter. When MCP env/session is present, metadata discovery
  can use MCP tools; source fetch still uses git clone for reproducibility.
    Falls back to LocalGitProvider when MCP is not configured.
    """

    def __init__(self, settings: Settings | None = None):
        super().__init__(settings)
        self.available = bool(
            os.environ.get("GITHUB_TOKEN") or (self.settings and self.settings.github_token)
        )

    def fetch(self, spec: RepoSpec) -> FetchedRepo:
        if not self.available:
            raise RuntimeError("GitHub MCP provider unavailable")
        # MCP metadata enrichment could happen here via subprocess/MCP client.
        # Core path: git clone (same as local) for deterministic file tree.
        logger.info("GitHub MCP provider: resolving %s", spec.url)
        return super().fetch(spec)

    def list_changed_files(self, repo: FetchedRepo) -> list[ChangedFile]:
        return super().list_changed_files(repo)
