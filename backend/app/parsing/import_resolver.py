"""Resolve import statements to files inside the repository.

Resolution is path-based (no interpreter, no package installation), so it is deliberately heuristic:
* Python absolute imports: map every `.py` file to its dotted module name (`src/pkg/a.py` -> `src.pkg.a`
  and `pkg.a`), then match the imported module by exact name or by dotted suffix, preferring the
  shortest path. `from pkg import sub` also tries `pkg.sub` as a module.
* Python relative imports: resolved from the importing file's package (`level` dots).
* JS/TS: relative specifiers (`./x`, `../y`) are resolved with the usual extension and `index.*` rules.
  Bare specifiers (`react`, `@scope/pkg`) are external packages and stay unresolved, as do path aliases.
Unresolved imports are kept (with `resolved_file_id = NULL`) — they still tell us about external deps.
"""

from __future__ import annotations

import posixpath
from collections import defaultdict

from app.parsing.models import ParsedImport

_JS_EXTENSIONS = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")


def _python_module_names(path: str, package_dirs: set[str]) -> list[str]:
    """Dotted names a file can be imported as.

    A name may only start at a *package root*: the repository root or a directory whose parent is not
    a package. So `src/pkg/sub.py` (with `src/pkg/__init__.py`, no `src/__init__.py`) yields
    ['src.pkg.sub', 'pkg.sub'] but not 'sub' — otherwise `import json` would match `pkg/json.py`.
    """
    without_ext = path[: -len(".pyi")] if path.endswith(".pyi") else path[: -len(".py")]
    parts = without_ext.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    names = []
    for i in range(len(parts)):
        if i > 0 and "/".join(parts[:i]) in package_dirs:
            continue  # parts[:i] is inside a package, so the module cannot be imported from here
        names.append(".".join(parts[i:]))
    return names


def importable_module_name(path: str, all_paths: list[str] | set[str]) -> tuple[str, str]:
    """The shortest dotted name a Python file can be imported as, and the directory that must be on
    sys.path for that to work. `src/requests/auth.py` -> ("requests.auth", "src")."""
    package_dirs = {posixpath.dirname(p) for p in all_paths if posixpath.basename(p) == "__init__.py"}
    names = _python_module_names(path, package_dirs)
    module = min(names, key=lambda n: (n.count("."), len(n)))
    without_ext = path.rsplit(".", 1)[0]
    module_path = module.replace(".", "/")
    if without_ext.endswith("/__init__"):
        without_ext = without_ext[: -len("/__init__")]
    root = without_ext[: -len(module_path)].rstrip("/") if without_ext.endswith(module_path) else ""
    return module, root


class ImportResolver:
    def __init__(self, file_paths: list[str]) -> None:
        self.paths = set(file_paths)
        package_dirs = {posixpath.dirname(p) for p in file_paths if posixpath.basename(p) == "__init__.py"}
        self.python_modules: dict[str, list[str]] = defaultdict(list)
        for path in file_paths:
            if path.endswith((".py", ".pyi")):
                for module in _python_module_names(path, package_dirs):
                    self.python_modules[module].append(path)
        for candidates in self.python_modules.values():
            candidates.sort(key=lambda p: (p.count("/"), len(p)))

    def resolve(self, importer_path: str, language: str, imp: ParsedImport) -> list[str]:
        """Return repository paths this import refers to (possibly several for `from . import a, b`)."""
        if language == "python":
            return self._resolve_python(importer_path, imp)
        return self._resolve_js(importer_path, imp.module)

    # --- Python --------------------------------------------------------------------------------
    def _python_lookup(self, module: str) -> str | None:
        candidates = self.python_modules.get(module)
        return candidates[0] if candidates else None

    def _resolve_python(self, importer_path: str, imp: ParsedImport) -> list[str]:
        if imp.level > 0:
            package_dir = posixpath.dirname(importer_path)
            for _ in range(imp.level - 1):
                package_dir = posixpath.dirname(package_dir)
            base = package_dir.replace("/", ".") if package_dir else ""
            module = ".".join(p for p in (base, imp.module) if p)
            results: list[str] = []
            if imp.module:
                found = self._exact_python(module)
                if found:
                    results.append(found)
            for name in imp.names:  # `from . import utils` -> utils may be a submodule
                if name != "*":
                    found = self._exact_python(".".join(p for p in (module, name) if p))
                    if found and found not in results:
                        results.append(found)
            return results

        results = []
        if imp.module:
            for name in imp.names:  # prefer the most specific match: `from a import b` where b is a module
                if name != "*":
                    found = self._python_lookup(f"{imp.module}.{name}")
                    if found:
                        results.append(found)
            found = self._python_lookup(imp.module)
            if found and found not in results:
                results.append(found)
        return results

    def _exact_python(self, dotted: str) -> str | None:
        path = dotted.replace(".", "/")
        for candidate in (f"{path}.py", f"{path}/__init__.py", f"{path}.pyi"):
            if candidate in self.paths:
                return candidate
        return None

    # --- JavaScript / TypeScript -------------------------------------------------------------
    def _resolve_js(self, importer_path: str, specifier: str) -> list[str]:
        if not specifier.startswith("."):
            return []  # package or alias import
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer_path), specifier))
        if base.startswith(".."):
            return []
        # `./x.js` may refer to `x.ts` in TypeScript projects.
        stems = [base]
        root, ext = posixpath.splitext(base)
        if ext in (".js", ".jsx", ".mjs", ".cjs"):
            stems.append(root)
        for stem in stems:
            for suffix in _JS_EXTENSIONS:
                candidate = stem + suffix
                if candidate in self.paths:
                    return [candidate]
        return []
