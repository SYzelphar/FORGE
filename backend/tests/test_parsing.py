"""Tree-sitter extraction, syntax-aware chunking and import resolution."""

from __future__ import annotations

from app.parsing.chunker import build_chunks, window_ranges
from app.parsing.import_resolver import ImportResolver, importable_module_name
from app.parsing.models import ParsedImport
from app.parsing.treesitter_parser import parse_source

PY = '''import os
from .models import User

@app.route("/login")
def login(request):
    """Log in."""
    return check(request)

class Service(Base):
    def run(self):
        def helper():
            return work()
        return self.go(helper())
'''


def test_python_symbols_imports_and_calls() -> None:
    parsed = parse_source("svc.py", "python", PY)
    assert parsed.parsed and parsed.error is None
    symbols = {s.qualified_name: s for s in parsed.symbols}
    assert symbols["login"].kind == "function"
    assert (symbols["login"].start_line, symbols["login"].end_line) == (4, 7), "decorator is part of the range"
    assert symbols["login"].docstring == "Log in."
    assert symbols["Service"].kind == "class"
    assert symbols["Service.run"].kind == "method"
    assert symbols["Service.run.helper"].kind == "function"
    modules = [(i.module, i.level, i.names) for i in parsed.imports]
    assert ("os", 0, []) in modules and ("models", 1, ["User"]) in modules
    calls = {(c.callee, c.receiver) for c in parsed.calls}
    assert ("check", None) in calls and ("go", "self") in calls and ("route", "app") in calls
    helper_call = next(c for c in parsed.calls if c.callee == "work")
    assert parsed.symbols[helper_call.caller_index].qualified_name == "Service.run.helper"


def test_typescript_symbols_and_imports() -> None:
    ts = (
        'import { a, b as c } from "./lib";\n'
        "export const handler = async (req: Req) => { return a(req); };\n"
        "export class View { render(): string { return this.fmt(); } }\n"
        "export interface Item { id: string }\n"
        'const pkg = require("lodash");\n'
    )
    parsed = parse_source("src/view.ts", "typescript", ts)
    kinds = {s.qualified_name: s.kind for s in parsed.symbols}
    assert kinds == {"handler": "function", "View": "class", "View.render": "method", "Item": "interface"}
    assert {i.module for i in parsed.imports} == {"./lib", "lodash"}
    assert not any(c.callee == "require" for c in parsed.calls)


def test_syntax_errors_still_parse_partially() -> None:
    parsed = parse_source("bad.py", "python", "def ok():\n    return 1\n\ndef broken(:\n    pass\n")
    assert parsed.parsed and parsed.error and "syntax" in parsed.error
    assert any(s.name == "ok" for s in parsed.symbols)


def test_window_ranges_overlap_and_cover() -> None:
    assert window_ranges(1, 10, 80, 20) == [(1, 10)]
    ranges = window_ranges(1, 200, 80, 20)
    assert ranges == [(1, 80), (61, 140), (121, 200)]


def test_chunking_functions_large_classes_and_leftovers() -> None:
    methods = "\n".join(f"    def m{i}(self):\n" + "        x = 1\n" * 8 for i in range(12))
    source = "import os\nCONSTANT = 3\n\n\ndef top():\n    return 1\n\n\nclass Big:\n    attr = 1\n\n" + methods + "\n"
    parsed = parse_source("big.py", "python", source)
    chunks = build_chunks(parsed, source, max_lines=60, window_lines=40, overlap=10)
    types = [c.chunk_type for c in chunks]
    assert types.count("method") == 12
    assert "class_header" in types and "function" in types and "module" in types
    module_chunk = next(c for c in chunks if c.chunk_type == "module")
    assert module_chunk.start_line == 1 and "CONSTANT" in module_chunk.content
    function_chunk = next(c for c in chunks if c.chunk_type == "function")
    assert function_chunk.symbol_label == "function top"
    # Every chunk's content matches its line range exactly.
    lines = source.splitlines()
    for chunk in chunks:
        assert chunk.content == "\n".join(lines[chunk.start_line - 1 : chunk.end_line])


def test_long_function_is_windowed_with_part_labels() -> None:
    source = "def long():\n" + "    x = 1\n" * 150  # 151 lines
    parsed = parse_source("long.py", "python", source)
    chunks = build_chunks(parsed, source, max_lines=100, window_lines=80, overlap=20)
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 80), (61, 140), (121, 151)]
    assert chunks[0].symbol_label == "function long (part 1/3)"


def test_text_files_use_windows() -> None:
    from app.parsing.models import ParsedFile

    text = "\n".join(f"line {i}" for i in range(1, 151))
    chunks = build_chunks(ParsedFile(path="README.md", language="markdown"), text, max_lines=120, window_lines=80, overlap=20)
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 80), (61, 140), (121, 150)]
    assert all(c.chunk_type == "text" for c in chunks)


def test_import_resolution_python_and_js() -> None:
    paths = [
        "src/pkg/__init__.py", "src/pkg/models.py", "src/pkg/sub/__init__.py", "src/pkg/sub/util.py",
        "src/pkg/json.py", "web/a.ts", "web/lib/index.ts", "web/b.js",
    ]
    resolver = ImportResolver(paths)
    assert resolver.resolve("src/pkg/sub/util.py", "python", ParsedImport("models", ["User"], 1, level=2)) == ["src/pkg/models.py"]
    assert resolver.resolve("x.py", "python", ParsedImport("pkg.models", ["User"], 1)) == ["src/pkg/models.py"]
    assert resolver.resolve("x.py", "python", ParsedImport("pkg", ["sub"], 1)) == ["src/pkg/sub/__init__.py", "src/pkg/__init__.py"]
    # `import json` must not resolve to src/pkg/json.py (that module is pkg.json, not json).
    assert resolver.resolve("x.py", "python", ParsedImport("json", [], 1)) == []
    assert resolver.resolve("web/a.ts", "typescript", ParsedImport("./lib", [], 1)) == ["web/lib/index.ts"]
    assert resolver.resolve("web/a.ts", "typescript", ParsedImport("./b.js", [], 1)) == ["web/b.js"]
    assert resolver.resolve("web/a.ts", "typescript", ParsedImport("react", [], 1)) == []


def test_importable_module_name() -> None:
    paths = ["src/requests/__init__.py", "src/requests/auth.py", "app.py"]
    assert importable_module_name("src/requests/auth.py", paths) == ("requests.auth", "src")
    assert importable_module_name("app.py", paths) == ("app", "")
