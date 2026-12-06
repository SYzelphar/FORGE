"""Syntax-aware chunking (ADR-004).

Goal: each chunk is a unit a developer would name — a function, a method, a small class — with its
exact line range, so retrieval hits are meaningful and citations are precise.

Algorithm for a parsed file:
1. Top-level symbols (functions, classes, interfaces...) become chunks.
2. A class longer than `max_lines` is split structurally: a `class_header` chunk (signature, docstring,
   attributes before the first method) plus one `method` chunk per method.
3. Any unit still longer than `max_lines` is cut into overlapping windows (`window_lines` with
   `overlap` lines shared), each keeping its true line range and a "(part i/n)" label.
4. Lines no unit covers (imports, constants, route registration, class attributes between methods)
   are grouped into contiguous ranges and emitted as `module` / `class_part` chunks.
Files without a grammar, or that failed to parse, are chunked as overlapping `text` windows.
"""

from __future__ import annotations

from app.parsing.models import Chunk, ParsedFile, ParsedSymbol

CONTAINER_KINDS = ("class", "interface", "enum")


def window_ranges(start: int, end: int, window: int, overlap: int) -> list[tuple[int, int]]:
    """Split [start, end] into windows of `window` lines that overlap by `overlap` lines."""
    if end - start + 1 <= window:
        return [(start, end)]
    step = max(1, window - overlap)
    ranges: list[tuple[int, int]] = []
    current = start
    while True:
        stop = min(current + window - 1, end)
        ranges.append((current, stop))
        if stop == end:
            return ranges
        current += step


class _ChunkBuilder:
    def __init__(self, parsed: ParsedFile, lines: list[str], max_lines: int, window: int, overlap: int) -> None:
        self.parsed = parsed
        self.lines = lines
        self.max_lines = max_lines
        self.window = window
        self.overlap = overlap
        self.chunks: list[Chunk] = []
        self.covered = [False] * (len(lines) + 2)  # 1-based line coverage map

    def content(self, start: int, end: int) -> str:
        return "\n".join(self.lines[start - 1 : end])

    def emit(self, chunk_type: str, start: int, end: int, symbol: ParsedSymbol | None) -> None:
        """Emit one logical unit, splitting into windows if it is too long."""
        start, end = self._trim_blank(start, end)
        if start > end:
            return
        label = f"{symbol.kind} {symbol.qualified_name}" if symbol else None
        ranges = window_ranges(start, end, self.window, self.overlap) if end - start + 1 > self.max_lines else [(start, end)]
        for i, (s, e) in enumerate(ranges, start=1):
            part = (i, len(ranges)) if len(ranges) > 1 else None
            part_label = f"{label} (part {i}/{len(ranges)})" if label and part else label
            self.chunks.append(
                Chunk(
                    path=self.parsed.path,
                    language=self.parsed.language,
                    chunk_type=chunk_type,
                    start_line=s,
                    end_line=e,
                    content=self.content(s, e),
                    symbol_index=symbol.index if symbol else None,
                    symbol_label=part_label,
                    part=part,
                )
            )
        for line in range(start, end + 1):
            self.covered[line] = True

    def _trim_blank(self, start: int, end: int) -> tuple[int, int]:
        while start <= end and not self.lines[start - 1].strip():
            start += 1
        while end >= start and not self.lines[end - 1].strip():
            end -= 1
        return start, end

    def build(self) -> list[Chunk]:
        symbols = self.parsed.symbols
        children: dict[int, list[ParsedSymbol]] = {}
        for symbol in symbols:
            if symbol.parent_index is not None:
                children.setdefault(symbol.parent_index, []).append(symbol)

        for symbol in sorted((s for s in symbols if s.parent_index is None), key=lambda s: s.start_line):
            if any(self.covered[symbol.start_line : symbol.end_line + 1]):
                continue  # overlapping top-level ranges (rare, e.g. syntax errors): first one wins
            methods = [c for c in children.get(symbol.index, []) if c.kind == "method"]
            if symbol.kind in CONTAINER_KINDS and symbol.line_span > self.max_lines and methods:
                methods.sort(key=lambda m: m.start_line)
                self.emit("class_header", symbol.start_line, methods[0].start_line - 1, symbol)
                for method in methods:
                    self.emit("method", method.start_line, method.end_line, method)
                # Class-level lines between methods are picked up below as `class_part` chunks.
            else:
                chunk_type = "class" if symbol.kind in CONTAINER_KINDS else (
                    "function" if symbol.kind == "function" else symbol.kind
                )
                self.emit(chunk_type, symbol.start_line, symbol.end_line, symbol)

        self._emit_uncovered(symbols)
        self.chunks.sort(key=lambda c: (c.start_line, c.end_line))
        return self.chunks

    def build_text_windows(self) -> list[Chunk]:
        for start, end in window_ranges(1, len(self.lines), self.window, self.overlap):
            start, end = self._trim_blank(start, end)
            if start <= end:
                self.chunks.append(
                    Chunk(self.parsed.path, self.parsed.language, "text", start, end, self.content(start, end))
                )
        return self.chunks

    def _emit_uncovered(self, symbols: list[ParsedSymbol]) -> None:
        containers = [s for s in symbols if s.parent_index is None and s.kind in CONTAINER_KINDS]
        line = 1
        total = len(self.lines)
        while line <= total:
            if self.covered[line] or not self.lines[line - 1].strip():
                line += 1
                continue
            start = line
            while line <= total and not self.covered[line]:
                line += 1
            end = line - 1
            owner = next((c for c in containers if c.start_line <= start and end <= c.end_line), None)
            self.emit("class_part" if owner else "module", start, end, owner)


def build_chunks(
    parsed: ParsedFile,
    text: str,
    *,
    max_lines: int,
    window_lines: int,
    overlap: int,
) -> list[Chunk]:
    """Chunk one file. Parsed files get syntax-aware chunks; everything else gets text windows."""
    lines = text.splitlines()
    if not lines:
        return []
    builder = _ChunkBuilder(parsed, lines, max_lines, window_lines, overlap)
    return builder.build() if parsed.parsed else builder.build_text_windows()
