"""Decide which files in a repository are worth indexing.

A file is indexed only if it passes every rule, in this order:
1. Not inside an excluded directory (VCS metadata, dependencies, virtualenvs, build output, caches).
2. Not matched by a `.gitignore` (root and nested ones are honoured).
3. Not an excluded file pattern (lock files, minified bundles, source maps, compiled artefacts).
4. Has a language FORGE understands (see `app.parsing.languages`).
5. Not larger than `FORGE_MAX_FILE_KB` and not empty.
6. Is text (no NUL byte, valid UTF-8) and not minified (very long lines).
Each rejection is counted so the UI can show *why* files were skipped.
"""

from __future__ import annotations

import fnmatch
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pathspec

from app.parsing.languages import detect_language

EXCLUDED_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", "node_modules", "bower_components", ".venv", "venv", "env", ".env",
        "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".nox", ".eggs",
        "build", "dist", "out", "target", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache",
        "coverage", "htmlcov", ".idea", ".vscode", "site-packages", ".gradle", ".cache", "vendor",
        ".terraform", ".serverless",
    }
)
EXCLUDED_DIR_SUFFIXES = (".egg-info", ".dist-info")

EXCLUDED_FILE_PATTERNS = (
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock", "uv.lock",
    "Cargo.lock", "composer.lock", "*.min.js", "*.min.css", "*.map", "*.bundle.js", "*.chunk.js",
    "*.pyc", "*.pyo", "*.so", "*.dll", "*.dylib", "*.exe", "*.class", "*.jar", "*.o", "*.a",
)

# WHY: changelogs mention every feature by name, so they outrank the implementation in keyword search
# while saying nothing about how the code works. Measured on the evaluation repo (docs/EVALUATION.md).
CHANGELOG_PREFIXES = ("changelog", "history", "changes", "release_notes", "release-notes")

MINIFIED_MAX_LINE_CHARS = 2000
MINIFIED_AVG_LINE_CHARS = 300


@dataclass(frozen=True)
class ScannedFile:
    path: str  # repository-relative POSIX path
    abs_path: Path
    language: str
    size_bytes: int
    text: str


@dataclass
class ScanResult:
    files: list[ScannedFile] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)  # reason -> count
    truncated: bool = False  # True if FORGE_MAX_FILES was reached


def is_excluded_dir(name: str) -> bool:
    return name in EXCLUDED_DIRS or name.endswith(EXCLUDED_DIR_SUFFIXES)


def is_excluded_file(name: str) -> bool:
    lowered = name.lower()
    if lowered.startswith(CHANGELOG_PREFIXES) and lowered.endswith((".md", ".rst", ".txt")):
        return True
    return any(fnmatch.fnmatchcase(lowered, pattern.lower()) for pattern in EXCLUDED_FILE_PATTERNS)


def decode_text(raw: bytes) -> str | None:
    """Return decoded text, or None if the bytes look binary or are not UTF-8."""
    if b"\x00" in raw[:8192]:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text.lstrip("﻿")  # drop a UTF-8 BOM so line 1 is real code


def looks_minified(text: str) -> bool:
    lines = text.splitlines() or [""]
    longest = max(len(line) for line in lines)
    average = len(text) / len(lines)
    return longest > MINIFIED_MAX_LINE_CHARS or average > MINIFIED_AVG_LINE_CHARS


def _load_gitignore(directory: Path) -> pathspec.PathSpec | None:
    gitignore = directory / ".gitignore"
    if not gitignore.is_file():
        return None
    try:
        lines = gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return pathspec.GitIgnoreSpec.from_lines(lines)


def scan_repository(root: Path, *, max_file_bytes: int, max_files: int) -> ScanResult:
    """Walk `root` and return the indexable files plus skip statistics.

    Symlinks are never followed (a symlink could point outside the repository).
    """
    result = ScanResult()
    root = root.resolve()
    # Stack of (directory relative to root, spec) for every .gitignore seen on the current path.
    ignore_specs: dict[str, pathspec.PathSpec] = {}

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir

        spec = _load_gitignore(current)
        if spec is not None:
            ignore_specs[rel_dir] = spec

        def ignored(rel_path: str, is_dir: bool) -> bool:
            for base, base_spec in ignore_specs.items():
                if base and not (rel_path == base or rel_path.startswith(base + "/")):
                    continue
                local = rel_path[len(base) + 1 :] if base else rel_path
                if base_spec.match_file(local + ("/" if is_dir else "")):
                    return True
            return False

        kept_dirs = []
        for name in sorted(dirnames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if (current / name).is_symlink():
                result.skipped["symlink"] += 1
            elif is_excluded_dir(name):
                result.skipped["excluded_directory"] += 1
            elif ignored(rel, is_dir=True):
                result.skipped["gitignored"] += 1
            else:
                kept_dirs.append(name)
        dirnames[:] = kept_dirs  # prune the walk in place

        for name in sorted(filenames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            abs_path = current / name
            if abs_path.is_symlink():
                result.skipped["symlink"] += 1
                continue
            if name == ".gitignore" or is_excluded_file(name):
                result.skipped["excluded_file"] += 1
                continue
            if ignored(rel, is_dir=False):
                result.skipped["gitignored"] += 1
                continue
            language = detect_language(rel)
            if language is None:
                result.skipped["unsupported_type"] += 1
                continue
            size = abs_path.stat().st_size
            if size == 0:
                result.skipped["empty"] += 1
                continue
            if size > max_file_bytes:
                result.skipped["too_large"] += 1
                continue
            text = decode_text(abs_path.read_bytes())
            if text is None:
                result.skipped["binary_or_non_utf8"] += 1
                continue
            if looks_minified(text):
                result.skipped["minified_or_generated"] += 1
                continue
            if len(result.files) >= max_files:
                result.truncated = True
                result.skipped["file_limit_reached"] += 1
                continue
            result.files.append(ScannedFile(rel, abs_path, language, size, text))

    return result
