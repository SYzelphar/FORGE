"""Path safety helpers shared by ingestion and tools.

Two layers are used everywhere a user- or model-supplied path touches the filesystem:
1. `normalize_relative_path` rejects anything that is not a plain relative POSIX path.
2. `resolve_within` resolves the final path and checks it is still inside the allowed root
   (defends against symlinks and anything layer 1 missed).
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path, PurePosixPath

from app.core.errors import UnsafeInputError

_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def normalize_relative_path(raw: str) -> str:
    """Return a clean relative POSIX path or raise UnsafeInputError.

    Rejects: empty paths, NUL bytes, absolute paths, Windows drive letters, and any `..` segment.
    Backslashes are treated as separators so `a\\..\\b` cannot sneak through.
    """
    if not raw or "\x00" in raw:
        raise UnsafeInputError("Empty path or NUL byte in path.")
    candidate = raw.replace("\\", "/").strip()
    if candidate.startswith("/") or _DRIVE_RE.match(candidate):
        raise UnsafeInputError(f"Absolute paths are not allowed: {raw!r}")
    parts = PurePosixPath(candidate).parts
    if any(part == ".." for part in parts):
        raise UnsafeInputError(f"Path traversal is not allowed: {raw!r}")
    normalized = posixpath.normpath(candidate)
    if normalized in ("", "."):
        raise UnsafeInputError("Path refers to the root directory.")
    return normalized


def resolve_within(root: Path, relative: str) -> Path:
    """Join `relative` onto `root` and guarantee the resolved result stays inside `root`."""
    safe_relative = normalize_relative_path(relative)
    root_resolved = root.resolve()
    target = (root_resolved / safe_relative).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise UnsafeInputError(f"Path escapes the repository root: {relative!r}")
    return target
