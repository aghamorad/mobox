"""Commit-based self-updater for MoBox (checks aghamorad/mobox main)."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.error import URLError
from urllib.request import Request, urlopen

REPO_OWNER = "aghamorad"
REPO_NAME = "mobox"
REPO_BRANCH = "main"
REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class UpdateStatus:
    local_commit: str
    remote_commit: Optional[str]
    remote_message: str
    update_available: bool
    error: Optional[str] = None

    @property
    def short_local(self) -> str:
        return self.local_commit[:7] if self.local_commit else "unknown"

    @property
    def short_remote(self) -> str:
        return self.remote_commit[:7] if self.remote_commit else "unknown"


def get_local_commit(repo_root: Path = REPO_ROOT) -> str:
    env_sha = os.environ.get("MOBOX_BUILD_COMMIT", "").strip()
    if env_sha and env_sha != "unknown":
        return env_sha
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def check_for_updates(repo_root: Path = REPO_ROOT, timeout: float = 8.0) -> UpdateStatus:
    """A development preview is never equivalent to live main by SHA alone."""
    return UpdateStatus(get_local_commit(repo_root), None, "Pinned preview; choose a release manually.", False)


def apply_update(repo_root: Path = REPO_ROOT) -> tuple[bool, str]:
    return False, "Pinned preview: open the release page and choose your version. No Git changes were made."
