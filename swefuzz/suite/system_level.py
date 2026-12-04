#!/usr/bin/env python3
"""Decide, from the source alone, whether a generated test drives the program
at its entry point or pokes at internals.

A system-level test starts the program the way a user does: it calls the CLI
entry (through the `run_cli` fixture the harness installs) or spawns the binary.
A module-level test imports the package and calls a function inside it. Only the
former exercises argument parsing, config resolution, I/O and the wiring between
modules, which is the whole point of the system-level task.

The check is purely static (AST), so a round's output can be judged the moment
it is written, without running anything.

What is scanned for each test function:
  * its own body (including decorators such as parametrize arguments)
  * every helper function or method it calls, transitively, that is defined in
    the same file
  * every fixture it requests that is defined in the same file, transitively
  * module-level statements of the file (expected values computed by calling
    the package at import time count against every test in the file)
  * functions imported from helper modules inside the tests directory,
    transitively; import-time package calls in such a module count against
    every test in the importing file

Verdicts per test function:
  system     calls an allowed entry, and nothing it reaches calls the package
  module     calls a function inside the target package directly (or via a
             helper, fixture, module-level statement or helper module)
  no-entry   neither: it never starts the program (asserts on nothing relevant)
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

# Ways to start the program that count as a user entry.
ENTRY_CALLS = {
    "run_cli",            # the fixture the harness installs (in-process main)
    "cli",                # common alias people give that fixture
    "subprocess.run",
    "subprocess.call",
    "subprocess.check_output",
    "subprocess.check_call",
    "subprocess.Popen",
    "os.system",
    "os.popen",
    "runpy.run_module",
    "runpy.run_path",
}

FIXTURE_DECORATORS = {"pytest.fixture", "fixture"}


def _normalize_entries(raw: str) -> set[str]:
    """Accept the conf's `module:function` and the dotted forms a test would write.

    `isort.main:main` becomes {"isort.main.main", "main.main"}. The bare
    function name is deliberately *not* included: a test-local `def main()`
    must not count as starting the program. `from isort.main import main;
    main()` is still recognised because the import table resolves `main` to
    `isort.main.main` before matching.
    """
    out: set[str] = set()
    for item in (raw or "").replace(",", " ").split():
        dotted = item.replace(":", ".")
        out.add(dotted)
        parts = dotted.split(".")
        if len(parts) >= 2:
            out.add(".".join(parts[-2:]))           # `main.main(...)`
    return out


def _dotted(node: ast.AST) -> str:
    """Best-effort dotted name for a call target."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    else:
        return ""
    return ".".join(reversed(parts))


class _Imports:
    """Map local names back to the module they came from."""

    def __init__(self) -> None:
        self.local_to_dotted: dict[str, str] = {}
        # (module dotted or None for relative, level, names) for helper lookup
        self.raw: list[tuple[str, int]] = []

    def visit(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.local_to_dotted[a.asname or a.name.split(".")[0]] = a.name
                    self.raw.append((a.name, 0))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                self.raw.append((mod, node.level or 0))
                if node.level:      # relative import: a local helper, not the target
                    continue
                for a in node.names:
                    local = a.asname or a.name
                    self.local_to_dotted[local] = f"{mod}.{a.name}" if mod else a.name

    def is_imported(self, name: str) -> bool:
        return name in self.local_to_dotted

    def resolve(self, dotted: str) -> str:
        if not dotted:
            return ""
        head, _, rest = dotted.partition(".")
        base = self.local_to_dotted.get(head)
        if not base:
            return dotted
        return f"{base}.{rest}" if rest else base


def _in_package(dotted: str, packages: set[str]) -> bool:
    head = dotted.split(".")[0]
    return head in packages


def _is_fixture(fn: ast.AST) -> bool:
    for deco in getattr(fn, "decorator_list", []) or []:
        target = deco.func if isinstance(deco, ast.Call) else deco
        name = _dotted(target)
        if name in FIXTURE_DECORATORS or name.endswith(".fixture"):
            return True
    return False


def _arg_names(fn: ast.AST) -> list[str]:
    args = getattr(fn, "args", None)
    if args is None:
        return []
    names = [a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs]]
    return [n for n in names if n not in ("self", "cls")]


def _is_test_fn(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")


def _calls_in(node: ast.AST, imports: _Imports, packages: set[str], allowed: set[str],
              ) -> tuple[bool, list[str], list[str]]:
    """(started, internal package calls, local callee names) for one AST subtree."""
    started = False
    internal: list[str] = []
    local: list[str] = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        # click/typer style: CliRunner().invoke(main, [...]) starts the program
        # at its command entry with argv, the same as run_cli does. Checked on
        # the attribute name so `Runner().invoke(...)` (no dotted name) counts.
        if isinstance(sub.func, ast.Attribute) and sub.func.attr == "invoke" and sub.args:
            target = _dotted(sub.args[0])
            if target and (target in allowed or imports.resolve(target) in allowed):
                started = True
                continue
        # The fixture is often carried on an object: `self.run_cli(...)` in a
        # Repo/helper class, `ctx.cli(...)`. That still starts the program, and
        # the attribute owner is not something this static pass can follow.
        if isinstance(sub.func, ast.Attribute) and sub.func.attr in allowed:
            started = True
            continue
        raw = _dotted(sub.func)
        if not raw:
            continue
        resolved = imports.resolve(raw)
        if raw in allowed or resolved in allowed:
            started = True
            continue
        if _in_package(resolved, packages):
            internal.append(resolved)
            continue
        # Anything else is a candidate for closure walking (same-file helper,
        # self.method, or a name imported from a helper module); reach() decides.
        local.append(raw)
    return started, internal, local


def _helper_module_path(path: Path, tests_dir: Path, mod: str, level: int) -> Path | None:
    """Resolve an import to a file inside the tests directory, or None."""
    if level:
        base = path.parent
        for _ in range(level - 1):
            base = base.parent
        rel = mod.replace(".", "/") if mod else ""
        bases = [base]
    else:
        if not mod:
            return None
        # `from util import x` (tests dir on sys.path) or `from tests.util import x`
        # (repo root on sys.path): try both roots; the hit must be inside tests_dir.
        bases = [tests_dir, tests_dir.parent, tests_dir.parent.parent]
        rel = mod.replace(".", "/")
    for base in bases:
        for cand in (base / f"{rel}.py", base / rel / "__init__.py"):
            if rel and cand.is_file():
                try:
                    cand.resolve().relative_to(tests_dir.resolve())
                except ValueError:
                    continue
                return cand.resolve()
    return None


class _FileAnalysis:
    """Everything the classifier needs to know about one Python file."""

    def __init__(self, path: Path, packages: set[str], allowed: set[str], tests_dir: Path) -> None:
        self.path = path.resolve()
        self.packages = packages
        self.allowed = allowed
        self.tests_dir = tests_dir
        self.tree = ast.parse(path.read_text(encoding="utf-8"))
        self.imports = _Imports()
        self.imports.visit(self.tree)
        self.module_funcs: dict[str, ast.AST] = {}
        self.class_methods: dict[str, dict[str, ast.AST]] = {}
        self.class_bases: dict[str, list[str]] = {}
        module_level_nodes: list[ast.AST] = []
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.module_funcs[node.name] = node
            elif isinstance(node, ast.ClassDef):
                methods: dict[str, ast.AST] = {}
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods[child.name] = child
                    else:
                        module_level_nodes.append(child)     # class attributes
                self.class_methods[node.name] = methods
                self.class_bases[node.name] = [_dotted(b) for b in node.bases if _dotted(b)]
            else:
                module_level_nodes.append(node)
        # Package calls outside any function run at import time and count
        # against every test in the file.
        self.module_level_internal: list[str] = []
        for node in module_level_nodes:
            _, internal, _ = _calls_in(node, self.imports, packages, allowed)
            self.module_level_internal.extend(f"{c} (module-level)" for c in internal)
        # Names imported from helper modules inside the tests directory:
        # local name -> (analysis of that module, function name or None).
        self.helper_names: dict[str, tuple[_FileAnalysis, str | None]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    mod_path = _helper_module_path(self.path, tests_dir, a.name, 0)
                    an = _analysis_for(mod_path, packages, allowed, tests_dir)
                    if an is not None and an.path != self.path:
                        self.helper_names[a.asname or a.name.split(".")[0]] = (an, None)
            elif isinstance(node, ast.ImportFrom):
                mod_path = _helper_module_path(self.path, tests_dir, node.module or "", node.level or 0)
                an = _analysis_for(mod_path, packages, allowed, tests_dir)
                if an is None or an.path == self.path:
                    continue
                for a in node.names:
                    self.helper_names[a.asname or a.name] = (an, a.name)
                # Import-time work in the helper module happens for every test.
                self.module_level_internal.extend(
                    f"{c} (via {an.path.name})" for c in an.module_level_internal)

    def find_method(self, cls: str | None, name: str, _depth: int = 0
                    ) -> tuple["_FileAnalysis", str, ast.AST] | None:
        """Resolve self.<name> for class cls, walking base classes in this file
        and in imported helper modules. Returns (analysis, class, method)."""
        if not cls or _depth > 8:
            return None
        m = self.class_methods.get(cls, {}).get(name)
        if m is not None:
            return self, cls, m
        for base in self.class_bases.get(cls, []):
            head, _, rest = base.partition(".")
            if base in self.class_methods:                      # same file
                hit = self.find_method(base, name, _depth + 1)
            elif head in self.helper_names:                     # imported class or module
                an, fname = self.helper_names[head]
                target_cls = fname if fname else rest.split(".")[0]
                hit = an.find_method(target_cls, name, _depth + 1)
            else:
                hit = None
            if hit is not None:
                return hit
        return None

    def reach(self, fn: ast.AST, cls: str | None, _seen: set[tuple[str, int]] | None = None,
              ) -> tuple[bool, list[str]]:
        """Walk fn and everything it reaches: same-file helpers and fixtures
        (transitively), and functions imported from helper modules."""
        seen = _seen if _seen is not None else set()
        started = False
        internal: list[str] = []
        queue: list[tuple[ast.AST, str | None, str | None]] = [(fn, cls, None)]
        while queue:
            node, node_cls, via = queue.pop()
            key = (str(self.path), id(node))
            if key in seen:
                continue
            seen.add(key)
            s, internal_here, local_calls = _calls_in(node, self.imports, self.packages, self.allowed)
            started = started or s
            internal.extend(f"{c} (via {via})" if via else c for c in internal_here)
            for name in _arg_names(node):
                target = self.module_funcs.get(name)
                if target is not None and _is_fixture(target):
                    queue.append((target, None, f"fixture {name}"))
                elif node_cls and name in self.class_methods.get(node_cls, {}) \
                        and _is_fixture(self.class_methods[node_cls][name]):
                    queue.append((self.class_methods[node_cls][name], node_cls, f"fixture {name}"))
                elif name in self.helper_names:
                    an, fname = self.helper_names[name]
                    target = an.module_funcs.get(fname or name)
                    if target is not None and _is_fixture(target):
                        s2, i2 = an.reach(target, None, seen)
                        started = started or s2
                        internal.extend(f"{c} (via {an.path.name}:{target.name})" for c in i2)
            for raw in local_calls:
                head, _, rest = raw.partition(".")
                if head in ("self", "cls") and node_cls:
                    hit = self.find_method(node_cls, rest.split(".")[0])
                    if hit is not None:
                        an, owner, method = hit
                        if an is self:
                            queue.append((method, owner, f"{head}.{rest}"))
                        else:                                   # inherited from a helper module
                            s2, i2 = an.reach(method, owner, seen)
                            started = started or s2
                            internal.extend(f"{c} (via {an.path.name}:{owner}.{method.name})" for c in i2)
                elif not rest and head in self.module_funcs:
                    queue.append((self.module_funcs[head], None, head))
                elif head in self.helper_names:
                    an, fname = self.helper_names[head]
                    target_name = fname if fname else rest.split(".")[0]
                    target = an.module_funcs.get(target_name)
                    if target is not None:
                        s2, i2 = an.reach(target, None, seen)
                        started = started or s2
                        internal.extend(f"{c} (via {an.path.name}:{target_name})" for c in i2)
        return started, internal


_ANALYSIS_CACHE: dict[Path, "_FileAnalysis | None"] = {}


def _analysis_for(mod_path: Path | None, packages: set[str], allowed: set[str],
                  tests_dir: Path) -> "_FileAnalysis | None":
    if mod_path is None:
        return None
    if mod_path not in _ANALYSIS_CACHE:
        # cached before it is built: helper modules that import each other (a -> b -> a) get the one in progress, filled
        # in when its __init__ returns, instead of recursing until RecursionError; a None placeholder would make a
        # verdict depend on import order (F-27); reach() keeps
        # a seen set and find_method a depth cap, so call cycles end
        an = _ANALYSIS_CACHE[mod_path] = _FileAnalysis.__new__(_FileAnalysis)
        try:
            an.__init__(mod_path, packages, allowed, tests_dir)
        except (SyntaxError, UnicodeDecodeError, OSError):
            _ANALYSIS_CACHE[mod_path] = None
    return _ANALYSIS_CACHE[mod_path]


def classify_file(path: Path, packages: set[str], entries: set[str],
                  tests_dir: Path | None = None, import_time: bool = True) -> list[dict]:
    """One verdict per test function in the file.

    import_time=True (harness default): package calls made at import time, in the
    test file or in a helper module it imports, count against every test in the
    file, because they execute package code during the pytest session and
    would inflate coverage. Surveys of developer suites pass False: developers routinely
    build a `Mode()`/config object at module level, and that is not a bypass.
    """
    tests_dir = (tests_dir or path.parent).resolve()
    allowed = ENTRY_CALLS | entries
    _ANALYSIS_CACHE.clear()
    try:
        an = _FileAnalysis(path, packages, allowed, tests_dir)
    except (SyntaxError, UnicodeDecodeError) as exc:
        return [{"test": "<unparsable>", "class": None, "verdict": "module",
                 "reason": f"cannot parse: {exc}"}]

    out: list[dict] = []

    def emit(fn: ast.AST, cls: str | None) -> None:
        started, internal = an.reach(fn, cls)
        if import_time:
            internal = internal + an.module_level_internal
        rec: dict = {"test": fn.name, "class": cls}
        if import_time and an.module_level_internal:   # drop-unit: no edit of the defs removes it
            rec["import_time"] = True
        if internal:
            rec["verdict"] = "module"
            uniq = sorted(set(internal))
            rec["reason"] = "calls " + ", ".join(uniq[:3]) + (" ..." if len(uniq) > 3 else "") + " directly"
        elif started:
            rec["verdict"] = "system"
            rec["reason"] = ""
        else:
            rec["verdict"] = "no-entry"
            rec["reason"] = "never starts the program"
        out.append(rec)

    for node in an.tree.body:
        if _is_test_fn(node):
            emit(node, None)
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if _is_test_fn(child):
                    emit(child, node.name)
    return out


def scan(tests_dir: Path, packages: set[str], entries: set[str],
         import_time: bool = True) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    files = sorted(set(tests_dir.rglob("test_*.py")) | set(tests_dir.rglob("*_test.py")) | set(tests_dir.rglob("*_tests.py")))
    for f in files:
        rows = classify_file(f, packages, entries, tests_dir=tests_dir, import_time=import_time)
        if rows:
            result[str(f.relative_to(tests_dir))] = rows
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tests", type=Path, required=True)
    ap.add_argument("--packages", required=True, help="space/comma separated top-level packages under test")
    ap.add_argument("--entries", default="", help="entry points, e.g. 'isort.main:main'")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lenient-import-time", action="store_true",
                    help="do not count import-time package calls against tests (developer-test surveys)")
    args = ap.parse_args()

    packages = {p.split(".")[0] for p in args.packages.replace(",", " ").split() if p}
    entries = _normalize_entries(args.entries)
    if not args.tests.is_dir():
        print(f"no such dir: {args.tests}", file=sys.stderr)
        return 1
    res = scan(args.tests, packages, entries, import_time=not args.lenient_import_time)
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    counts = {"system": 0, "module": 0, "no-entry": 0}
    for fname, rows in res.items():
        for r in rows:
            counts[r["verdict"]] += 1
            if r["verdict"] != "system":
                loc = f"{fname}::{r['class'] + '::' if r.get('class') else ''}{r['test']}"
                print(f"{r['verdict']:9} {loc}  ({r['reason']})")
    total = sum(counts.values())
    print(f"\n{total} tests: {counts['system']} system, {counts['module']} module-level, {counts['no-entry']} no-entry")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
