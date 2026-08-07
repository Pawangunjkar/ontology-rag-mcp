"""Deploy provider interface and factory."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from ontology_core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class DeployProvider(ABC):
    @abstractmethod
    def deploy(self, product: str) -> dict:
        ...


def get_deploy_provider(settings: Settings | None = None) -> DeployProvider:
    settings = settings or get_settings()
    if settings.deploy_provider == "ssh":
        from ontology_deploy.ssh_provider import SSHDeployProvider

        provider = SSHDeployProvider(settings)
        if provider.available:
            return provider
        logger.warning("SSH deploy unavailable; falling back to docker")
    from ontology_deploy.docker_provider import DockerDeployProvider

    return DockerDeployProvider(settings)
