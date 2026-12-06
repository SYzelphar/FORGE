# 4. Repository Ingestion and Code Parsing

## 4.1 Obtaining a repository

**ZIP upload.** `repository_service.create_from_upload` streams the upload to `data/uploads/<id>.zip` in
1 MB blocks, counting bytes as they arrive. It never trusts `Content-Length` and never holds the whole file
in memory. Above `FORGE_MAX_UPLOAD_MB` (50) the partial file is deleted and the API returns
`413 limit_exceeded`. `ingestion/archive.py::safe_extract_zip` then:

1. validates **every** entry name before writing anything: backslashes are normalised, and absolute paths,
   drive letters and `..` segments raise `UnsafeInputError`. One bad entry aborts the whole archive (Zip Slip);
2. skips symlink entries, detected from the Unix mode bits in `external_attr`;
3. rejects encrypted entries and any entry whose compression ratio exceeds 200 (zip bombs);
4. counts the bytes **actually written** against `FORGE_MAX_REPO_MB`, because archive headers can lie;
5. skips excluded directories (`node_modules`, `.git`, …) and strips a single top-level folder.

**Git URL.** `git_clone.validate_git_url` accepts only `https://` on an allowlisted host (GitHub, GitLab
and Bitbucket by default), with no credentials and no custom port. The clone command is a fixed argument
list (no shell). `protocol.allow=never` and `protocol.https.allow=always` disable `file://`, `ssh://`,
`git://` and `ext::`, redirects are not followed, the clone is shallow with no submodules or LFS, it has a
timeout, and the size is checked afterwards. The URL comes after `--` so it can never be parsed as an option.

## 4.2 Filtering files

`file_filter.scan_repository` walks the tree without following symlinks and applies the rules in order,
**counting each rejection by reason** (shown on the Overview tab):

| Rule | Example |
|---|---|
| excluded directory | `.git`, `node_modules`, `.venv`, `build`, `dist`, `__pycache__`, `vendor`, `*.egg-info` |
| `.gitignore` | the root and every nested `.gitignore`, matched with `pathspec` gitwildmatch semantics |
| excluded file | lock files, `*.min.js`, `*.map`, compiled artefacts, changelogs (ADR-020) |
| unsupported type | anything without a parsed or text language mapping |
| size | empty files, or files above `FORGE_MAX_FILE_KB` (512) |
| binary or non-UTF-8 | a NUL byte in the first 8 KB, or failed UTF-8 decoding |
| minified | any line over 2,000 characters, or an average line over 300 |
| file limit | more than `FORGE_MAX_FILES` (5,000) indexable files |

On psf/requests: 88 files indexed; 37 skipped as unsupported types, 3 excluded files, 1 empty.

## 4.3 How Tree-sitter works

Tree-sitter is an incremental parser generator. Each language ships a grammar compiled to C. Parsing
produces a **concrete syntax tree**: every node has a `type` (`function_definition`, `call`,
`import_from_statement`), named fields (`name`, `body`, `parameters`), and exact byte and row/column
positions. Two properties matter for FORGE:

* **Error tolerance.** A file with a syntax error still produces a tree, with `ERROR` nodes where parsing
  failed, so broken code (exactly what someone debugging has) is still indexed. FORGE records
  "partially parsed" in the file's `parse_error`.
* **Uniformity.** One API covers Python, JavaScript, TypeScript and TSX. Only the node-type names differ.

## 4.4 Extracting functions, classes, imports and calls

`parsing/treesitter_parser.py` walks the tree **iteratively** (an explicit stack, so deep nesting cannot
hit Python's recursion limit) while carrying the innermost enclosing symbol:

```python
if node_type in ("function_definition", "class_definition"):
    body = node.child_by_field_name("body")
    kind = "class" if node_type == "class_definition" else (
        "method" if enclosing is not None and enclosing == enclosing_class else "function")
    index = self.add_symbol(name=..., kind=kind, range_node=range_override or node, ...)
    for child in reversed(body.children):
        stack.append((child, index, new_class, None))   # children see this symbol as enclosing
```

* A `def` directly inside a class body is a **method**; a `def` inside a function is a nested
  **function** with a dotted qualified name (`Service.run.helper`).
* For a `decorated_definition`, the symbol's line range **includes the decorators**: the
  `@app.route("/login")` line belongs to `login`.
* JS/TS: `function`, `class` and `method_definition` nodes, plus `const handler = async () => {}`
  (a function-valued variable declarator) and TS `interface` / `type` / `enum`. `export` wrappers extend the
  range. `require("x")` and dynamic `import("x")` are recorded as imports.
* Every `call` / `call_expression` records the callee's last name (`get` in `self.session.get()`), the
  receiver text (`self.session`), the line and the enclosing symbol.

**Resolution** (after all files are stored): `import_resolver.py` maps imports to repository files.
Python modules can only be imported from package roots, so `import json` does not match
`pkg/json.py`. Relative imports are resolved from the importer's package, and JS uses the extension and
`index.*` rules. `pipeline.resolve_call` links calls to symbols by name in a fixed order: own class for
`self.x()`, a unique match in the same file, a unique match in an imported file, then a unique match
across the repository for bare calls. Anything ambiguous stays unresolved rather than being guessed.
On psf/requests, 98 of 263 imports (the rest are external packages) and 1,072 of 2,590 call sites resolved.

## 4.5 Syntax-aware chunking

Chunks are the units that get embedded and retrieved. `parsing/chunker.py` (ADR-004):

1. each top-level function, and each class of at most `chunk_max_lines` (120) lines, becomes one chunk;
2. a larger class becomes a **class_header** chunk (signature, docstring, attributes up to the first
   method) plus one chunk per **method**;
3. any unit still longer than 120 lines is split into 80-line windows overlapping by 20, each keeping its
   true line range and a "(part i/n)" label;
4. lines no unit covers (imports, constants, route tables, class attributes between methods) become
   **module** / **class_part** chunks;
5. non-parsed files (Markdown, YAML, Go, …) become 80-line **text** windows.

The text that gets indexed is `path + "\n" + "method Session.request" + "\n" + code`. The prefix lets both
BM25 and the embedding model match file and symbol names even when the body never mentions them. On
psf/requests the 694 chunks break down as 330 methods, 137 functions, 59 classes, 11 class headers, 58
module chunks and 132 text windows.

## 4.6 Preserving source locations

Every row carries 1-based, inclusive line numbers taken from Tree-sitter positions (`row + 1`). Blank lines
are trimmed from chunk edges *before* the range is recorded, and a unit test asserts that every chunk's
content equals exactly `lines[start-1:end]`. Tools re-read files through `_read_lines`, which serves only
indexed files and re-checks the resolved path stays inside the repository snapshot. A citation like
`src/requests/sessions.py:159-280` is therefore always reproducible.

## 4.7 Metadata storage

SQLite through stdlib `sqlite3` (ADR-002), with WAL mode, foreign keys and one short-lived connection per
unit of work. The pipeline writes files, symbols (with `parent_id`), chunks, imports and calls in **one
transaction**, so a failure never leaves a half-indexed repository. Indexes are written to a `.building`
directory and swapped in only when complete. Progress (`stage`, `progress`, `message`) is updated at most
every 0.3 s, so polling never contends with the writer.
