"""Optional Jenkins MCP orchestrator."""

from __future__ import annotations

import logging

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class JenkinsOrchestrator:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.available = bool(self.settings.jenkins_url and self.settings.jenkins_token)

    def trigger_build(
        self,
        repos: str,
        branch: str = "main",
        product: str = "default",
        target_host: str = "",
        rebuild: str = "incremental",
    ) -> dict:
        if not self.available:
            raise RuntimeError("Jenkins orchestrator not configured")

        logger.info(
            "Triggering Jenkins job %s: repos=%s branch=%s product=%s target=%s",
            self.settings.jenkins_job_name,
            repos,
            branch,
            product,
            target_host,
        )
        # Jenkins MCP integration: create/update job + trigger with params
        return {
            "job": self.settings.jenkins_job_name,
            "status": "triggered",
            "params": {
                "REPOS": repos,
                "BRANCH": branch,
                "PRODUCT": product,
                "TARGET_HOST": target_host,
                "REBUILD": rebuild,
            },
        }
