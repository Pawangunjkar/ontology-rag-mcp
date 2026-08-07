"""Optional Linux SSH MCP deploy adapter."""

from __future__ import annotations

import logging

from ontology_core.config import Settings, get_settings
from ontology_deploy.base import DeployProvider

logger = logging.getLogger(__name__)


class SSHDeployProvider(DeployProvider):
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.available = bool(self.settings.ssh_host and self.settings.ssh_username)

    def deploy(self, product: str) -> dict:
        if not self.available:
            raise RuntimeError("SSH deploy provider not configured")

        host = self.settings.ssh_host
        port = self._allocate_port(host, base=8765)
        solr_port = self._allocate_port(host, base=8983)

        logger.info("SSH deploy to %s — MCP port %d, Solr port %d", host, port, solr_port)
        # In production, this invokes Linux SSH MCP tools to:
        # 1. Sync platform code to target
        # 2. Create venv + install deps
        # 3. Start Solr + MCP as background service
        # 4. Health-check and return mcp.json snippet

        return {
            "provider": "ssh",
            "host": host,
            "mcp_port": port,
            "solr_port": solr_port,
            "mcp_url": f"http://{host}:{port}/mcp",
            "mcp_json": {f"{product}-ontology": {"url": f"http://{host}:{port}/mcp"}},
        }

    def _allocate_port(self, host: str, base: int) -> int:
        # Port allocation persisted per product — simplified stub
        return base
