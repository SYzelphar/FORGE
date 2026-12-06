"""Python-specific analysis with the standard-library `ast` module (ADR-003).

Two uses:
1. Deterministic review rules. A rule match is a *confirmed* finding (code proves it exists); the LLM
   reviewer then explains impact and adds *potential* risks it cannot prove.
2. Validating generated test code before anyone can run it: it must parse, contain tests, and import
   only names that really exist in the repository.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

SUBPROCESS_FUNCS = frozenset({"run", "call", "check_call", "check_output", "Popen"})


@dataclass
class StaticFinding:
    rule: str
    title: str
    category: str
    severity: str
    start_line: int
    end_line: int
    code: str
    explanation: str

    def to_dict(self) -> dict:
        return asdict(self)


def _segment(source_lines: list[str], node: ast.AST) -> str:
    start = getattr(node, "lineno", 1)
    end = getattr(node, "end_lineno", start) or start
    return "\n".join(source_lines[start - 1 : min(end, start + 4)])


def _call_name(node: ast.Call) -> tuple[str | None, str | None]:
    """(receiver, name) for `mod.func(...)` / `func(...)`."""
    if isinstance(node.func, ast.Name):
        return None, node.func.id
    if isinstance(node.func, ast.Attribute):
        receiver = node.func.value.id if isinstance(node.func.value, ast.Name) else None
        return receiver, node.func.attr
    return None, None


def run_static_rules(source: str) -> tuple[list[StaticFinding], str | None]:
    """Return (findings, syntax_error). A syntax error is itself reported as a finding by callers."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [], f"SyntaxError at line {exc.lineno}: {exc.msg}"
    lines = source.splitlines()
    findings: list[StaticFinding] = []

    def add(rule: str, title: str, category: str, severity: str, node: ast.AST, explanation: str) -> None:
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start) or start
        findings.append(StaticFinding(rule, title, category, severity, start, end, _segment(lines, node), explanation))

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                add("bare-except", "Bare `except:` catches everything", "error_handling", "medium", node,
                    "A bare except also catches KeyboardInterrupt and SystemExit and hides the real error.")
            elif (
                isinstance(node.type, ast.Name)
                and node.type.id in ("Exception", "BaseException")
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass)
            ):
                add("swallowed-exception", "Exception silently swallowed", "error_handling", "medium", node,
                    "`except Exception: pass` discards the error with no logging, making failures invisible.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
                is_mutable_call = isinstance(default, ast.Call) and isinstance(default.func, ast.Name) and default.func.id in ("list", "dict", "set")
                if isinstance(default, (ast.List, ast.Dict, ast.Set)) or is_mutable_call:
                    add("mutable-default", f"Mutable default argument in `{node.name}`", "logic", "medium", default,
                        "Default values are created once at definition time; mutations leak between calls.")
        elif isinstance(node, ast.Call):
            receiver, name = _call_name(node)
            if receiver is None and name in ("eval", "exec"):
                add("eval-exec", f"Use of `{name}()`", "security", "high", node,
                    f"`{name}` executes arbitrary code; with any external input this is code injection.")
            if receiver == "subprocess" and name in SUBPROCESS_FUNCS:
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        add("shell-true", "`subprocess` with `shell=True`", "security", "high", node,
                            "With shell=True, any interpolated input is interpreted by the shell (command injection).")
            if receiver == "pickle" and name in ("load", "loads"):
                add("pickle-load", "Unpickling data", "security", "high", node,
                    "pickle can execute arbitrary code while loading; never unpickle untrusted data.")
            if receiver == "yaml" and name == "load" and not any(kw.arg == "Loader" for kw in node.keywords):
                add("yaml-load", "`yaml.load` without an explicit Loader", "security", "medium", node,
                    "Without a safe Loader, YAML input can construct arbitrary Python objects; use yaml.safe_load.")
        elif isinstance(node, ast.Compare):
            for op, comparator in zip(node.ops, node.comparators, strict=True):
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comparator, ast.Constant) and comparator.value is None:
                    add("none-equality", "Comparison to None with ==/!=", "maintainability", "low", node,
                        "Use `is None` / `is not None`; `==` can be overridden by __eq__.")
    findings.sort(key=lambda f: f.start_line)
    return findings, None


@dataclass
class TestValidation:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    test_functions: list[str] = field(default_factory=list)
    repo_imports: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def validate_generated_tests(
    code: str,
    resolve_module: Callable[[str], set[str] | None],
) -> TestValidation:
    """Check generated pytest code before it can be executed.

    `resolve_module(name)` returns the top-level names defined by repository module `name`
    (e.g. "requests.auth"), or None if `name` is not a repository module. A `from <repo module> import X`
    where X is not defined there is reported as an error: it means the generator invented an API.
    """
    result = TestValidation(ok=False)
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        result.errors.append(f"Generated code does not parse: line {exc.lineno}: {exc.msg}")
        return result

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            result.test_functions.append(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            defined = resolve_module(node.module)
            if defined is not None:
                result.repo_imports.append(node.module)
                for alias in node.names:
                    if alias.name != "*" and alias.name not in defined:
                        result.errors.append(f"`{alias.name}` is not defined in repository module `{node.module}`")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if resolve_module(alias.name) is not None:
                    result.repo_imports.append(alias.name)

    if not result.test_functions:
        result.errors.append("No test functions (names starting with `test`) were generated.")
    if not result.repo_imports:
        result.warnings.append("The tests do not import any repository module directly.")
    result.ok = not result.errors
    return result


def top_level_names(source: str) -> set[str]:
    """Names a module binds at top level (defs, classes, assignments, imports/re-exports)."""
    names: set[str] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return names
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names
