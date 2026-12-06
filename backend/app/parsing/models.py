"""Plain data structures produced by parsing and chunking (before they are stored in SQLite).

All line numbers are 1-based and inclusive, matching what editors show.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ParsedSymbol:
    index: int  # position in ParsedFile.symbols; used as a local id before database ids exist
    name: str
    qualified_name: str  # e.g. "SessionRedirectMixin.resolve_redirects"
    kind: str  # function | class | method | interface | type | enum
    start_line: int
    end_line: int
    signature: str
    docstring: str | None = None
    parent_index: int | None = None

    @property
    def line_span(self) -> int:
        return self.end_line - self.start_line + 1


@dataclass
class ParsedImport:
    module: str  # as written: "os.path", "./utils", "" for `from . import x`
    names: list[str]
    line: int
    level: int = 0  # Python relative-import dots


@dataclass
class ParsedCall:
    callee: str  # last name component: `self.session.get()` -> "get"
    receiver: str | None  # text before the last dot: "self.session"; None for bare calls
    line: int
    caller_index: int | None  # innermost enclosing symbol, None at module level


@dataclass
class ParsedFile:
    path: str
    language: str
    symbols: list[ParsedSymbol] = field(default_factory=list)
    imports: list[ParsedImport] = field(default_factory=list)
    calls: list[ParsedCall] = field(default_factory=list)
    parsed: bool = False
    error: str | None = None


@dataclass
class Chunk:
    path: str
    language: str
    chunk_type: str  # function | method | class | class_header | class_part | module | text
    start_line: int
    end_line: int
    content: str
    symbol_index: int | None = None
    symbol_label: str | None = None  # e.g. "method Session.request"
    part: tuple[int, int] | None = None  # (i, n) when a unit was split into windows

    def search_text(self) -> str:
        """Text that is embedded and BM25-indexed: path and symbol give retrievers names to match."""
        header = [self.path]
        if self.symbol_label:
            header.append(self.symbol_label)
        return "\n".join(header) + "\n" + self.content
