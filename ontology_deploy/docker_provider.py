"""Docker compose deploy — default provider."""

from __future__ import annotations

import logging
import subprocess

from ontology_core.config import Settings, get_settings
from ontology_deploy.base import DeployProvider

logger = logging.getLogger(__name__)


class DockerDeployProvider(DeployProvider):
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def deploy(self, product: str) -> dict:
        logger.info("Docker deploy: ensuring compose stack is up")
        try:
            subprocess.run(
                ["docker", "compose", "up", "-d"],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            logger.warning("docker compose up failed: %s", exc)
        return {
            "provider": "docker",
            "mcp_url": f"http://localhost:{self.settings.mcp_port}/mcp",
            "solr_url": self.settings.solr_base_url,
        }
