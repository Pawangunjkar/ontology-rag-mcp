"""Local git clone via GitPython — default source provider."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import git
from git import Repo

from ontology_core.config import Settings, get_settings
from ontology_ingest.source.base import ChangedFile, FetchedRepo, RepoSpec, SourceProvider

logger = logging.getLogger(__name__)


def _repo_dir_name(url: str) -> str:
    name = url.rstrip("/").split("/")[-1]
    return re.sub(r"\.git$", "", name)


class LocalGitProvider(SourceProvider):
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.cache_dir = Path(self.settings.ingest_cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._sha_file = self.cache_dir / "commit_shas.json"
        self._shas: dict[str, str] = self._load_shas()

    def _load_shas(self) -> dict[str, str]:
        if self._sha_file.exists():
            return json.loads(self._sha_file.read_text())
        return {}

    def _save_shas(self) -> None:
        self._sha_file.write_text(json.dumps(self._shas, indent=2))

    def fetch(self, spec: RepoSpec) -> FetchedRepo:
        name = spec.name or _repo_dir_name(spec.url)
        dest = self.cache_dir / name
        previous_sha = self._shas.get(spec.url, "")

        env = os.environ.copy()
        if self.settings.github_token:
            # Inject token for private repos
            url = spec.url
            if url.startswith("https://") and "@" not in url:
                url = url.replace("https://", f"https://{self.settings.github_token}@")
        else:
            url = spec.url

        if dest.exists() and (dest / ".git").exists():
            logger.info("Pulling %s (branch=%s)", spec.url, spec.branch)
            repo = Repo(dest)
            repo.remotes.origin.fetch(depth=1)
            repo.git.checkout(spec.branch)
            repo.remotes.origin.pull(spec.branch)
        else:
            logger.info("Cloning %s (branch=%s)", spec.url, spec.branch)
            dest.mkdir(parents=True, exist_ok=True)
            repo = Repo.clone_from(
                url,
                dest,
                branch=spec.branch,
                depth=1,
                single_branch=True,
            )

        commit_sha = repo.head.commit.hexsha
        self._shas[spec.url] = commit_sha
        self._save_shas()

        root = dest / spec.subpath if spec.subpath else dest
        return FetchedRepo(spec=spec, local_path=root, commit_sha=commit_sha, previous_sha=previous_sha)

    def list_changed_files(self, repo: FetchedRepo) -> list[ChangedFile]:
        if not repo.previous_sha or repo.previous_sha == repo.commit_sha:
            return []

        git_repo = Repo(repo.local_path if (repo.local_path / ".git").exists() else repo.local_path.parent)
        try:
            diff = git_repo.git.diff("--name-status", repo.previous_sha, repo.commit_sha)
        except git.GitCommandError:
            return []

        changes: list[ChangedFile] = []
        for line in diff.strip().splitlines():
            parts = line.split("\t")
            if len(parts) == 2:
                status, path = parts
                action = {"A": "added", "M": "modified", "D": "deleted"}.get(status, "modified")
                changes.append(ChangedFile(path=path, action=action))
        return changes
