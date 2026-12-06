"""Extract symbols, imports and call sites from source code with Tree-sitter (ADR-003).

How it works: Tree-sitter turns source bytes into a concrete syntax tree whose nodes have a `type`
(e.g. `function_definition`) and exact start/end positions. We walk that tree once, iteratively (no
recursion limit problems on deeply nested code), carrying the innermost enclosing symbol so every call
site can be attributed to the function or method that makes it.

Tree-sitter is error tolerant: a file with a syntax error still yields a tree (with ERROR nodes), so
broken code — common when debugging — is still indexed.
"""

from __future__ import annotations

import re

from tree_sitter import Node

from app.parsing.languages import new_parser
from app.parsing.models import ParsedCall, ParsedFile, ParsedImport, ParsedSymbol

_WS_RE = re.compile(r"\s+")
_MAX_SIGNATURE = 300
_MAX_DOCSTRING = 600
_QUOTES = "'\"`"


def _text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def _lines(node: Node) -> tuple[int, int]:
    return node.start_point.row + 1, node.end_point.row + 1


def _signature(source: bytes, node: Node, body: Node | None) -> str:
    """Source text from the start of the definition to the start of its body, whitespace-collapsed."""
    end = body.start_byte if body is not None else node.end_byte
    raw = source[node.start_byte : end].decode("utf-8", errors="replace")
    sig = _WS_RE.sub(" ", raw).strip().rstrip(":{").strip()
    return sig[:_MAX_SIGNATURE]


def parse_source(path: str, language: str, text: str) -> ParsedFile:
    """Parse one file. Never raises: failures are reported in `ParsedFile.error`."""
    result = ParsedFile(path=path, language=language)
    source = text.encode("utf-8")
    try:
        tree = new_parser(language).parse(source)
        if language == "python":
            _PythonExtractor(source, result).run(tree.root_node)
        else:
            _JsTsExtractor(source, result).run(tree.root_node)
    except Exception as exc:  # grammar/runtime failure: caller falls back to text chunking
        result.symbols, result.imports, result.calls = [], [], []
        result.error = f"parser failure: {exc}"
        return result
    result.parsed = True
    if tree.root_node.has_error:
        result.error = "file contains syntax errors (partially parsed)"
    return result


class _Extractor:
    def __init__(self, source: bytes, out: ParsedFile) -> None:
        self.source = source
        self.out = out

    def add_symbol(
        self,
        *,
        name: str,
        kind: str,
        range_node: Node,
        def_node: Node,
        body: Node | None,
        parent: int | None,
        docstring: str | None = None,
    ) -> int:
        parent_symbol = self.out.symbols[parent] if parent is not None else None
        qualified = f"{parent_symbol.qualified_name}.{name}" if parent_symbol else name
        start, end = _lines(range_node)
        symbol = ParsedSymbol(
            index=len(self.out.symbols),
            name=name,
            qualified_name=qualified,
            kind=kind,
            start_line=start,
            end_line=end,
            signature=_signature(self.source, def_node, body),
            docstring=docstring,
            parent_index=parent,
        )
        self.out.symbols.append(symbol)
        return symbol.index


class _PythonExtractor(_Extractor):
    def run(self, root: Node) -> None:
        # Stack items: (node, enclosing symbol, enclosing class symbol, range override for decorators)
        stack: list[tuple[Node, int | None, int | None, Node | None]] = [(root, None, None, None)]
        while stack:
            node, enclosing, enclosing_class, range_override = stack.pop()
            node_type = node.type

            if node_type == "decorated_definition":
                definition = node.child_by_field_name("definition")
                if definition is not None:
                    # Decorators belong to the symbol's range (e.g. `@app.route(...)` lines).
                    stack.append((definition, enclosing, enclosing_class, node))
                    for child in node.children:
                        if child.type == "decorator":
                            stack.append((child, enclosing, enclosing_class, None))
                    continue

            if node_type in ("function_definition", "class_definition"):
                body = node.child_by_field_name("body")
                if node_type == "class_definition":
                    kind = "class"
                else:
                    # A def directly inside a class body is a method; inside a function it is nested.
                    kind = "method" if enclosing is not None and enclosing == enclosing_class else "function"
                index = self.add_symbol(
                    name=_text(node.child_by_field_name("name")),
                    kind=kind,
                    range_node=range_override or node,
                    def_node=node,
                    body=body,
                    parent=enclosing,
                    docstring=self._docstring(body),
                )
                new_class = index if kind == "class" else enclosing_class
                if body is not None:
                    for child in reversed(body.children):
                        stack.append((child, index, new_class, None))
                # Default argument values and base-class expressions can contain calls too.
                for field_name in ("parameters", "superclasses"):
                    extra = node.child_by_field_name(field_name)
                    if extra is not None:
                        stack.append((extra, enclosing, enclosing_class, None))
                continue

            if node_type == "import_statement":
                for child in node.children_by_field_name("name"):
                    target = child.child_by_field_name("name") if child.type == "aliased_import" else child
                    self.out.imports.append(ParsedImport(module=_text(target), names=[], line=_lines(node)[0]))
                continue

            if node_type == "import_from_statement":
                self._import_from(node)
                continue

            if node_type == "call":
                self._call(node, enclosing)

            for child in reversed(node.children):
                stack.append((child, enclosing, enclosing_class, None))

    def _docstring(self, body: Node | None) -> str | None:
        if body is None or not body.children:
            return None
        first = body.children[0]
        if first.type == "expression_statement" and first.children and first.children[0].type == "string":
            raw = _text(first.children[0])
            return raw.strip("\"' \n\r\t")[:_MAX_DOCSTRING] or None
        return None

    def _import_from(self, node: Node) -> None:
        module_node = node.child_by_field_name("module_name")
        level = 0
        module = ""
        if module_node is not None:
            if module_node.type == "relative_import":
                for child in module_node.children:
                    if child.type == "import_prefix":
                        level = _text(child).count(".")
                    elif child.type == "dotted_name":
                        module = _text(child)
            else:
                module = _text(module_node)
        names: list[str] = []
        for child in node.children_by_field_name("name"):
            target = child.child_by_field_name("name") if child.type == "aliased_import" else child
            names.append(_text(target))
        if any(child.type == "wildcard_import" for child in node.children):
            names.append("*")
        self.out.imports.append(ParsedImport(module=module, names=names, line=_lines(node)[0], level=level))

    def _call(self, node: Node, enclosing: int | None) -> None:
        function = node.child_by_field_name("function")
        if function is None:
            return
        if function.type == "identifier":
            callee, receiver = _text(function), None
        elif function.type == "attribute":
            callee = _text(function.child_by_field_name("attribute"))
            receiver = _text(function.child_by_field_name("object"))[:100]
        else:
            return
        if callee:
            self.out.calls.append(ParsedCall(callee, receiver, _lines(node)[0], enclosing))


class _JsTsExtractor(_Extractor):
    FUNCTION_DECLS = ("function_declaration", "generator_function_declaration")
    CLASS_DECLS = ("class_declaration", "abstract_class_declaration")
    FUNCTION_VALUES = ("arrow_function", "function_expression", "function", "generator_function")
    TYPE_DECLS = {"interface_declaration": "interface", "type_alias_declaration": "type", "enum_declaration": "enum"}

    def run(self, root: Node) -> None:
        # Stack items: (node, enclosing symbol, range override for `export ...` wrappers)
        stack: list[tuple[Node, int | None, Node | None]] = [(root, None, None)]
        while stack:
            node, enclosing, range_override = stack.pop()
            self._visit(node, enclosing, range_override, stack)

    def _visit(
        self,
        node: Node,
        enclosing: int | None,
        range_override: Node | None,
        stack: list[tuple[Node, int | None, Node | None]],
    ) -> None:
        node_type = node.type

        if node_type == "export_statement":
            declaration = node.child_by_field_name("declaration")
            if declaration is not None:
                # `export function f` / `export class C`: the symbol range includes `export`.
                stack.append((declaration, enclosing, node))
                return

        if node_type in self.FUNCTION_DECLS or node_type in self.CLASS_DECLS or node_type == "method_definition":
            if node_type in self.CLASS_DECLS:
                kind = "class"
            elif node_type == "method_definition":
                kind = "method"
            else:
                kind = "function"
            body = node.child_by_field_name("body")
            index = self.add_symbol(
                name=_text(node.child_by_field_name("name")) or "<anonymous>",
                kind=kind,
                range_node=range_override or node,
                def_node=node,
                body=body,
                parent=enclosing,
            )
            if body is not None:
                for child in reversed(body.children):
                    stack.append((child, index, None))
            return

        if node_type in self.TYPE_DECLS:
            self.add_symbol(
                name=_text(node.child_by_field_name("name")),
                kind=self.TYPE_DECLS[node_type],
                range_node=range_override or node,
                def_node=node,
                body=node.child_by_field_name("body"),
                parent=enclosing,
            )
            return

        if node_type in ("lexical_declaration", "variable_declaration"):
            self._variable_declaration(node, enclosing, range_override or node, stack)
            return

        if node_type == "import_statement":
            self._import(node)
            return

        if node_type in ("call_expression", "new_expression"):
            self._call(node, enclosing)

        for child in reversed(node.children):
            stack.append((child, enclosing, None))

    def _variable_declaration(
        self,
        decl: Node,
        enclosing: int | None,
        range_node: Node,
        stack: list[tuple[Node, int | None, Node | None]],
    ) -> None:
        """`const handler = async (req) => {...}` defines a function named `handler`.

        Function-valued declarators become symbols; every other declarator is walked normally so calls
        in initialisers (e.g. `const app = express()`) are still recorded.
        """
        for declarator in reversed(decl.children):
            if declarator.type != "variable_declarator":
                continue
            value = declarator.child_by_field_name("value")
            name_node = declarator.child_by_field_name("name")
            if value is not None and value.type in self.FUNCTION_VALUES and name_node is not None:
                index = self.add_symbol(
                    name=_text(name_node),
                    kind="function",
                    range_node=range_node,
                    def_node=decl,
                    body=value.child_by_field_name("body"),
                    parent=enclosing,
                )
                for child in reversed(value.children):
                    stack.append((child, index, None))
            else:
                stack.append((declarator, enclosing, None))

    def _import(self, node: Node) -> None:
        module = _text(node.child_by_field_name("source")).strip(_QUOTES)
        names: list[str] = []
        for child in node.children:
            if child.type != "import_clause":
                continue
            for part in child.children:
                if part.type == "identifier":
                    names.append(_text(part))
                elif part.type == "named_imports":
                    for spec in part.children:
                        if spec.type == "import_specifier":
                            names.append(_text(spec.child_by_field_name("name")))
                elif part.type == "namespace_import":
                    names.append("*")
        if module:
            self.out.imports.append(ParsedImport(module=module, names=names, line=_lines(node)[0]))

    def _call(self, node: Node, enclosing: int | None) -> None:
        target = node.child_by_field_name("function") or node.child_by_field_name("constructor")
        if target is None:
            return
        if target.type == "import":  # dynamic import("x")
            self._require(node)
            return
        if target.type == "identifier":
            callee, receiver = _text(target), None
            if callee == "require":  # CommonJS import, recorded as an import rather than a call
                self._require(node)
                return
        elif target.type == "member_expression":
            callee = _text(target.child_by_field_name("property"))
            receiver = _text(target.child_by_field_name("object"))[:100]
        else:
            return
        if callee:
            self.out.calls.append(ParsedCall(callee, receiver, _lines(node)[0], enclosing))

    def _require(self, node: Node) -> None:
        arguments = node.child_by_field_name("arguments")
        if arguments is None:
            return
        for arg in arguments.children:
            if arg.type == "string":
                module = _text(arg).strip(_QUOTES)
                if module:
                    self.out.imports.append(ParsedImport(module=module, names=[], line=_lines(node)[0]))
                return
