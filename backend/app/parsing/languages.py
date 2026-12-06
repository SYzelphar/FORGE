"""Language detection and Tree-sitter grammar loading.

Two tiers of support:
* PARSED languages have a Tree-sitter grammar: symbols, imports and calls are extracted and chunks
  follow syntax (functions, classes, methods).
* TEXT languages are indexed as overlapping line windows only (still searchable and citable).
Anything else is skipped during scanning.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import PurePosixPath

from tree_sitter import Language, Parser

PARSED_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
}

TEXT_EXTENSIONS: dict[str, str] = {
    ".md": "markdown",
    ".rst": "rst",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".cfg": "ini",
    ".ini": "ini",
    ".html": "html",
    ".css": "css",
    ".scss": "css",
    ".sql": "sql",
    ".sh": "shell",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".rb": "ruby",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".php": "php",
    ".swift": "swift",
}

# Extension-less files worth indexing.
TEXT_FILENAMES: dict[str, str] = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "procfile": "text",
}

PARSED_LANGUAGES = frozenset(PARSED_EXTENSIONS.values())


def detect_language(path: str) -> str | None:
    """Return the language for a repository-relative path, or None if FORGE does not index it."""
    pure = PurePosixPath(path)
    suffix = pure.suffix.lower()
    if suffix in PARSED_EXTENSIONS:
        return PARSED_EXTENSIONS[suffix]
    if suffix in TEXT_EXTENSIONS:
        return TEXT_EXTENSIONS[suffix]
    return TEXT_FILENAMES.get(pure.name.lower())


def is_parsed_language(language: str) -> bool:
    return language in PARSED_LANGUAGES


@lru_cache(maxsize=None)
def get_ts_language(language: str) -> Language:
    """Load (once) the Tree-sitter grammar for a parsed language."""
    if language == "python":
        import tree_sitter_python as grammar

        return Language(grammar.language())
    if language == "javascript":
        import tree_sitter_javascript as grammar

        return Language(grammar.language())
    if language == "typescript":
        import tree_sitter_typescript as grammar

        return Language(grammar.language_typescript())
    if language == "tsx":
        import tree_sitter_typescript as grammar

        return Language(grammar.language_tsx())
    raise ValueError(f"No Tree-sitter grammar registered for {language!r}")


def new_parser(language: str) -> Parser:
    # Parsers are cheap but not thread-safe, so each caller gets its own.
    return Parser(get_ts_language(language))
