"""Clone a Git repository from a user-supplied URL, safely (ADR-016).

Threats handled:
* SSRF / local file reads: only `https://` URLs on an allowlisted host; `file://`, `ssh://`, `git://`
  and `ext::` transports are disabled with `protocol.allow=never` + `protocol.https.allow=always`;
  redirects are not followed (they could lead to a non-allowlisted host).
* Credential leakage / hanging prompts: URLs with embedded credentials are rejected and terminal
  prompts are disabled.
* Size and time: shallow single-branch clone, no submodules, no LFS downloads, a hard timeout and a
  size check after cloning.
The URL is passed as a separate argv element after `--`, never through a shell.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from app.core.errors import ForgeError, LimitExceededError, UnsafeInputError
from app.ingestion.archive import remove_tree

_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")


def validate_git_url(url: str, allowed_hosts: list[str]) -> str:
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise UnsafeInputError("Only https:// Git URLs are supported.")
    if parsed.username or parsed.password:
        raise UnsafeInputError("URLs with embedded credentials are not allowed.")
    host = (parsed.hostname or "").lower()
    if host not in allowed_hosts:
        raise UnsafeInputError(
            f"Host {host!r} is not in FORGE_GIT_ALLOWED_HOSTS ({', '.join(allowed_hosts)})."
        )
    if parsed.port not in (None, 443):
        raise UnsafeInputError("Custom ports are not allowed for Git URLs.")
    path = parsed.path.strip("/")
    if path.count("/") < 1 or any(part in ("", ".", "..") for part in path.split("/")):
        raise UnsafeInputError("Git URL must look like https://host/owner/repository.")
    return f"https://{host}/{path}"


def validate_branch(branch: str | None) -> str | None:
    if branch is None or branch.strip() == "":
        return None
    branch = branch.strip()
    if not _BRANCH_RE.match(branch) or branch.startswith("-") or ".." in branch:
        raise UnsafeInputError("Invalid branch name.")
    return branch


def build_clone_command(url: str, destination: Path, branch: str | None) -> list[str]:
    command = [
        "git",
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "-c", "http.followRedirects=false",
        "-c", "core.symlinks=false",
        "clone",
        "--depth", "1",
        "--single-branch",
        "--no-recurse-submodules",
    ]
    if branch:
        command += ["--branch", branch]
    command += ["--", url, str(destination)]
    return command


def directory_size(path: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
        for name in filenames:
            file_path = Path(dirpath) / name
            if not file_path.is_symlink():
                total += file_path.stat().st_size
    return total


def clone_repository(
    url: str,
    destination: Path,
    *,
    branch: str | None,
    timeout_seconds: int,
    max_total_bytes: int,
) -> None:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "GIT_ASKPASS": "",
        "GCM_INTERACTIVE": "never",
    }
    command = build_clone_command(url, destination, branch)
    try:
        completed = subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=timeout_seconds, check=False
        )
    except FileNotFoundError as exc:
        raise ForgeError("git is not installed or not on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        remove_tree(destination)
        raise LimitExceededError(f"git clone timed out after {timeout_seconds}s.") from exc

    if completed.returncode != 0:
        remove_tree(destination)
        stderr = completed.stderr.strip().splitlines()
        raise ForgeError("git clone failed.", details={"stderr": stderr[-5:]})

    # The .git directory is not needed after cloning (FORGE indexes a snapshot).
    remove_tree(destination / ".git")
    size = directory_size(destination)
    if size > max_total_bytes:
        remove_tree(destination)
        raise LimitExceededError(
            f"Repository is {size // (1024 * 1024)} MB, above the {max_total_bytes // (1024 * 1024)} MB limit."
        )
