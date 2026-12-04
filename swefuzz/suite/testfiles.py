"""Agent test files as source: AST helpers, the drop-fail list (`_drop_fail_cases`), test-file discovery.
"""

from __future__ import annotations

import ast
import builtins
import fnmatch
import re
from collections import defaultdict
from pathlib import Path

from .. import known
from ..known import Known, Unknown


def _span(node: ast.AST) -> tuple[int, int] | None:
    lineno = getattr(node, "lineno", None)
    end = getattr(node, "end_lineno", None)
    if lineno is None or end is None:
        return None
    decos = getattr(node, "decorator_list", None) or []
    if decos:
        lineno = min(lineno, decos[0].lineno)
    return lineno, end


def _is_test_fn(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
        "test"
    )


def _name_of(node: ast.AST) -> str | None:
    """The name a body's statement binds: a def, or a one-name assignment (`test_zero = _make(0)`, and drop-fail's own
    lines). The one reader of the editor and _unshadow, so drop-fail reads back every pin it writes. It finds where a
    name of the junit (or scan) is bound; no name reads as a test by its form (a `test_inputs` list read as one would
    keep a file whose tests all failed)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    return None


def _names_of(body: list[ast.stmt]) -> dict[str, ast.stmt]:
    """The names a body leaves bound, each to its last binding (the one Python keeps); `name = None` binds none."""
    last = {name: n for n in body if (name := _name_of(n)) is not None}
    return {name: n for name, n in last.items()
            if not (isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and n.value.value is None)}


def _node_src(source: str, node: ast.AST) -> str:
    span = _span(node)
    if not span:
        return ""
    start, end = span
    lines = source.splitlines(keepends=True)
    return "".join(lines[start - 1 : min(end, len(lines))])


def _test_map(source: str) -> dict[str, str] | None:
    """Map test_name or Class::test_name -> exact source. None if unparseable."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    out: dict[str, str] = {}
    for node in tree.body:
        if _is_test_fn(node):
            out[node.name] = _node_src(source, node)
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if _is_test_fn(child):
                    out[f"{node.name}::{child.name}"] = _node_src(source, child)
    return out


def _is_superset(prior_src: str, current_src: str) -> bool:
    prior = _test_map(prior_src)
    current = _test_map(current_src)
    if prior is None or current is None:
        return False
    return all(current.get(name) == body for name, body in prior.items())


def _extra_keys(prior_src: str, current_src: str) -> set[str] | None:
    """Names in current that are new or whose body changed. None if current is junk."""
    current = _test_map(current_src)
    if current is None:
        return None
    prior = _test_map(prior_src) or {}
    return {name for name, body in current.items() if prior.get(name) != body}


def _used_test_names(source: str) -> set[str]:
    names: set[str] = set()
    for key in _test_map(source) or {}:
        names.add(key)
        names.add(key.split("::")[-1])
    return names


def _fresh_name(base: str, used: set[str], round_id: str) -> str:
    if base not in used:
        return base
    n = 0
    while True:
        cand = f"{base}__r{round_id}" if n == 0 else f"{base}__r{round_id}_{n}"
        if cand not in used:
            return cand
        n += 1


def _rename_def(src: str, old: str, new: str) -> str:
    return re.sub(
        rf"(?m)^([ \t]*(?:async[ \t]+)?def)[ \t]+{re.escape(old)}\b",
        rf"\1 {new}",
        src,
        count=1,
    )


def _slice_without_spans(source: str, node: ast.AST, drop: list[tuple[int, int]]) -> str:
    span = _span(node)
    if not span:
        return ""
    start, end = span
    lines = source.splitlines(keepends=True)
    keep = [True] * len(lines)
    for s, e in drop:
        for i in range(s - 1, min(e, len(lines))):
            keep[i] = False
    return "".join(lines[i] for i in range(start - 1, min(end, len(lines))) if keep[i])


def _class_with_extra_tests(
    source: str,
    node: ast.ClassDef,
    extra_keys: set[str],
    used: set[str],
    round_id: str,
) -> str | None:
    drop: list[tuple[int, int]] = []
    renames: list[tuple[str, str]] = []
    has_extra = False
    for child in node.body:
        if not _is_test_fn(child):
            continue
        key = f"{node.name}::{child.name}"
        if key in extra_keys or child.name in extra_keys:
            has_extra = True
            new_name = _fresh_name(child.name, used, round_id)
            used.add(new_name)
            used.add(f"{node.name}::{new_name}")
            if new_name != child.name:
                renames.append((child.name, new_name))
        else:
            span = _span(child)
            if span:
                drop.append(span)
    if not has_extra:
        return None
    piece = _slice_without_spans(source, node, drop)
    for old, new in renames:
        piece = _rename_def(piece, old, new)
    return piece


def _extra_module_source(
    current_src: str, extra_keys: set[str], used: set[str], round_id: str
) -> str | None:
    """Imports/helpers from current + only the new/changed tests (renamed on clash)."""
    tree = ast.parse(current_src)
    parts: list[str] = []
    any_test = False
    for node in tree.body:
        if _is_test_fn(node):
            if node.name not in extra_keys:
                continue
            new_name = _fresh_name(node.name, used, round_id)
            used.add(new_name)
            piece = _node_src(current_src, node)
            if new_name != node.name:
                piece = _rename_def(piece, node.name, new_name)
            parts.append(piece)
            any_test = True
        elif isinstance(node, ast.ClassDef):
            piece = _class_with_extra_tests(current_src, node, extra_keys, used, round_id)
            if piece and piece.strip():
                parts.append(piece)
                any_test = True
        elif _name_of(node) == DROPPED:          # the prior file's cases (drop-fail), not the new file's
            continue
        else:
            piece = _node_src(current_src, node)
            if piece.strip():
                parts.append(piece)
    if not any_test:
        return None
    return "\n\n".join(p.rstrip() for p in parts) + "\n"


def _iter_test_files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): path
        for path in sorted(root.rglob("test_*.py"))
        if path.is_file()
    }


def _unique_round_path(dest: Path, round_id: str) -> Path:
    stem = dest.stem
    rest = stem[5:] if stem.startswith("test_") else stem
    rest = rest.lstrip("_") or "extra"
    n = 0
    while True:
        name = f"test_r{round_id}_{rest}.py" if n == 0 else f"test_r{round_id}_{rest}_{n}.py"
        cand = dest.with_name(name)
        if not cand.exists():
            return cand
        n += 1


FAILED_DEF = "_failed_"   # a failing def a passing subclass still runs keeps its body under this prefix
SHADOW = "# drop-fail:"   # the comment of every line _strip_file adds to a body (keep-prior reads it: _unshadow)
# a test file's failing cases of parametrized tests whose other cases passed: drop-fail lists them (below the module,
# `Class::test_x[3]`) in this module-level name, and harness_entry deselects them in every run of the suite
DROPPED = "_drop_fail_cases"
# bases that carry no test: unittest's, and every builtin class (object, Exception: )
_NO_TESTS = {"TestCase", "unittest.TestCase", "IsolatedAsyncioTestCase", "unittest.IsolatedAsyncioTestCase"} | {
    n for n, v in vars(builtins).items() if isinstance(v, type)}
_OUT = "<outside>"        # an MRO's end outside the file


def _c3(seqs: list[list[str]]) -> list[str] | None:
    """Python's C3 merge; None where Python would refuse the class."""
    seqs, out = [list(s) for s in seqs if s], []
    while seqs:
        head = next((s[0] for s in seqs if not any(s[0] in t[1:] for t in seqs)), None)
        if head is None:
            return None
        out.append(head)
        seqs = [t for t in (s[1:] if s[0] == head else s for s in seqs) if t]
    return out


def _strip_file(path: Path, fail: set[tuple[str, ...]], keep: set[tuple[str, ...]]) -> Known | Unknown:
    """drop-fail's and drop-unit's edit of one test file: Known(its source without the tests of fail, each test of
    keep still collected as it ran), or Unknown when the file does not show where a test comes from. Keys are the
    run's junit cases (file::Class::name): (name,) a module's test, (Class, name) a method's as its class collected it.
    What goes is the caller's (the junit, drop-unit's scan); the source says only where, as far as the file shows
    it: a class's MRO by C3 over the file's classes, or a one-base chain that ends outside the file (super() reads
    the rest at run time); two bases, one from outside, are not known. A failing method's own def goes, and a
    `name = None` line shadows it at the end of its class only when its bases would still give the name (a plain
    class's re-added def is then simply collected; keep-prior drops a shadow a def overrides: _unshadow). A
    passing class whose test the edit would change is pinned to the def it ran (`name = Base.name`, or
    `Base._failed_name` for one that failed in Base). A module's failing test loses its def, or is shadowed at the
    end of the module when it has none (generated, imported). A junit name is found as a def or a one-name
    assignment (_name_of: a pin drop-fail wrote is read back as one), and an imported class's failing test is shadowed
    in a subclass bound to its name. No class is removed."""
    src = known.read("strip", path, Path.read_text, path, "utf-8")
    if isinstance(src, Unknown):
        return src
    src = src.get()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return Unknown("strip", path, f"unparsable: {e.msg}, line {e.lineno}")
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}   # the last of a name: the one bound
    # a Test class imported from a helper is collected in this module too: its failing tests are shadowed in a
    # subclass bound to its name at the end, its others still run as they did
    imported = {a.asname or a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names} - set(classes)
    rebind = sorted(k for k in fail if len(k) == 2 and k[0] in imported)
    fail, keep = ({k for k in ks if not (len(k) == 2 and k[0] in imported)} for ks in (fail, keep))
    edited = {k[1] for k in fail if len(k) == 2}
    out = sorted("::".join(k) for k in fail | {k for k in keep if len(k) == 2 and k[1] in edited}
                 if len(k) == 2 and k[0] not in classes)
    if out:                                      # nested or built at run time: no class body of the file's
        return Unknown("strip", path, f"could not place {', '.join(out[:5])}: no class of the file's top level")
    own = {c: set(_names_of(node.body)) for c, node in classes.items()}
    collected = fail | keep
    memo: dict[str, list[str] | None] = {}

    def mro(c: str) -> list[str] | None:
        if c not in memo:
            memo[c], seqs = None, []             # None while it is computed: a cycle is not known
            for b in map(ast.unparse, classes[c].bases):
                if b in classes and classes[b].lineno < classes[c].lineno:
                    seqs.append(mro(b))
                elif b not in _NO_TESTS:
                    seqs.append([_OUT])
            if None not in seqs and not classes[c].keywords and (len(seqs) < 2 or not any(_OUT in s for s in seqs)):
                tail = _c3(seqs + [[s[0] for s in seqs]])
                memo[c] = None if tail is None else [c, *tail]
        return memo[c]

    def origin(c: str, n: str) -> str | None:
        """The class of the def c.n ran (_OUT: from outside the file), None when the file does not show it."""
        for x in mro(c) or ():
            if x == _OUT or n in own[x]:
                return x
        return None                              # no MRO, or no body defines it (setattr after the class)

    def reach(c: str) -> set[str]:
        return {c} | {r for b in map(ast.unparse, classes[c].bases)
                      if b in classes and classes[b].lineno < classes[c].lineno for r in reach(b)}

    gone = {k for k in fail if len(k) == 2 and k[1] in own[k[0]]}
    shadow: dict[str, list[str]] = defaultdict(list)
    for c, n in sorted(k for k in fail if len(k) == 2):
        m = mro(c)
        if (c, n) in gone and m is not None and not any(x == _OUT or n in own[x] or (x, n) in collected for x in m[1:]):
            continue                             # nothing else would give c the name: its def goes, no line
        if (c, n) not in gone and m is not None and origin(c, n) is None:
            return Unknown("strip", path, f"could not place {c}::{n}: no class body of its MRO defines it")
        shadow[c].append(n)
    pins: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)   # class -> name -> (expression, origin)
    renamed: set[tuple[str, str]] = set()

    def after(c: str, n: str) -> str | None:
        """The class of the def c.n is after the edit (_OUT: from outside), None when it is no longer collected."""
        for x in mro(c) or ():
            if x == _OUT:
                return x
            if n in pins[x]:
                return pins[x][n][1]
            if n in shadow[x]:
                return None
            if n in own[x] and (x, n) not in gone:
                return x
        return None

    # a nested class's test the edit does not name (out: one it does is not placed) keeps whatever its body gives it
    for c, n in sorted((k for k in keep - fail if len(k) == 2 and k[0] in classes),
                       key=lambda k: (classes[k[0]].lineno, k[1])):
        was = origin(c, n)                       # a base's pins first: the file's order
        if was is None:
            if any((x, n) in gone or n in shadow[x] for x in reach(c)):
                return Unknown("strip", path, f"could not place {c}::{n}: its MRO is not known in the file")
            continue
        if after(c, n) == was:
            continue
        if was == _OUT:
            last = mro(c)[-2]
            pins[c][n] = (f'getattr(super({last}, {last}), "{n}", None)', was)
        elif (was, n) in gone:
            renamed.add((was, n))
            pins[c][n] = (f"{was}.{FAILED_DEF}{n}", was)
        else:
            pins[c][n] = (f"{was}.{n}", was)
    lines = src.splitlines(keepends=True)
    drop: list[tuple[int, int] | None] = []
    add: dict[int, list[str]] = {}               # lines to insert after line n
    for k in fail:
        if len(k) == 1:
            defs = [n for n in tree.body if _name_of(n) == k[0]]
            drop += [_span(d) for d in defs]
            if not defs:
                add.setdefault(len(lines), []).append(f"{k[0]} = None   {SHADOW} failed in this module\n")
    for c in sorted({c for c, _ in rebind}):
        add.setdefault(len(lines), []).extend([f"\nclass {c}({c}):   {SHADOW} imported, its failing tests shadowed\n"]
                                              + [f"    {n} = None   {SHADOW} failed in this module\n"
                                                 for x, n in rebind if x == c])
    for c, node in classes.items():
        mine = [n for n in own[c] if (c, n) in gone]
        if not mine and not shadow[c] and not pins[c]:
            continue
        for ch in node.body:
            if (name := _name_of(ch)) in mine:
                if (c, name) in renamed and not isinstance(ch, ast.Assign):
                    lines[ch.lineno - 1] = _rename_def(lines[ch.lineno - 1], name, FAILED_DEF + name)
                elif (c, name) in renamed:       # an assignment: its target (a one-line class's too)
                    t, b = ch.targets[0], lines[ch.lineno - 1].encode()
                    lines[ch.lineno - 1] = (b[:t.col_offset] + (FAILED_DEF + name).encode() + b[t.end_col_offset:]).decode()
                else:
                    drop.append(_span(ch))
        first = node.body[0]
        line = lines[first.lineno - 1].encode()
        indent = line[:first.col_offset].decode()
        if indent.strip():                       # a one-line class: its body goes on a line of its own
            lines[first.lineno - 1] = f"{indent.rstrip()}\n    {line[first.col_offset:].decode()}"
            indent = "    "
        rest = [ch for ch in node.body if not (_name_of(ch) in mine and (c, _name_of(ch)) not in renamed)]
        add.setdefault(node.end_lineno, []).extend(
            [f"{indent}{n} = None   {SHADOW} failed in this class\n" for n in sorted(shadow[c])]
            + [f"{indent}{n} = {e}   {SHADOW} passed in this class\n" for n, (e, _) in sorted(pins[c].items())]
            + ([] if rest or shadow[c] or pins[c] else [f"{indent}pass   {SHADOW} no test of its own left\n"]))
    keep_line = [True] * len(lines)
    for start, end in filter(None, drop):
        for i in range(start - 1, min(end, len(lines))):
            keep_line[i] = False
    out_lines: list[str] = []
    for i, line in enumerate(lines, 1):
        if keep_line[i - 1]:
            out_lines.append(line)
        if i in add:
            if out_lines and not out_lines[-1].endswith("\n"):      # the file's last line
                out_lines[-1] += "\n"
            out_lines += add[i]
    new = "".join(out_lines)
    try:
        ast.parse(new)
    except SyntaxError:
        return Unknown("strip", path, "the edit is not valid Python")
    return Known(new)


def _unshadow(src: str) -> str:
    """src without _strip_file's lines (`name = ...   # drop-fail: ...`) in a body that binds `name` itself (_name_of):
    the model's fixed test, added back above such a line, is then the one collected."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    lines, drop = src.splitlines(keepends=True), set()
    for body in [tree.body] + [n.body for n in tree.body if isinstance(n, ast.ClassDef)]:
        mine = {_name_of(n) for n in body if SHADOW not in lines[n.lineno - 1]} - {None, DROPPED}   # the model's
        drop |= {n.lineno - 1 for n in body if isinstance(n, ast.Assign) and _name_of(n) in mine
                 and n.lineno == n.end_lineno and SHADOW in lines[n.lineno - 1]}
    return "".join(l for i, l in enumerate(lines) if i not in drop)


def _dropped(src: str) -> frozenset[str] | None:
    """The cases src's DROPPED list names (its last binding at module level, the one Python keeps), empty without
    one; None when src does not parse or the list is not one of strings."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    nodes = [n for n in tree.body if _name_of(n) == DROPPED]
    if not nodes:
        return frozenset()
    try:
        got = ast.literal_eval(nodes[-1].value) if isinstance(nodes[-1], ast.Assign) else None
    except (ValueError, TypeError, RecursionError):
        return None
    return frozenset(got) if isinstance(got, list) and all(isinstance(c, str) for c in got) else None


def _case_key(case: str) -> tuple[str, ...]:
    """_strip_failed's key of a DROPPED case: `Class::test_x[3]` -> (Class, test_x), `test_x[3]` -> (test_x,)."""
    *cls, name = case.split("[", 1)[0].split("::")
    return (".".join(cls), name) if cls else (name,)


def _with_dropped(path: Path, src: str, add: set[str], gone: set[tuple[str, ...]]) -> Known | Unknown:
    """src with its DROPPED list (one line, the module's last) holding add too, without the cases of the tests in
    gone (their defs went: a def added back later is a new test), nor of a class's test its class no longer binds (a
    base's def went: drop-unit's edit of Base.test_x took TestSub::test_x too)."""
    have = _dropped(src)
    if have is None:
        return Unknown("strip", path, f"could not read its {DROPPED} list")
    tree = ast.parse(src)
    return Known(_set_dropped(src, {c for c in have | add if _case_key(c) not in gone
                                    and _still_bound(tree, _case_key(c))}))


def _set_dropped(src: str, cases: set[str]) -> str:
    """src without its module-level DROPPED bindings, and with one line naming cases at its end when there are any."""
    lines = src.splitlines(keepends=True)
    for n in ast.parse(src).body:
        if _name_of(n) == DROPPED:
            lines[n.lineno - 1:n.end_lineno] = [""] * (n.end_lineno - n.lineno + 1)
    new = "".join(lines)
    if cases:
        new = (new if not new or new.endswith("\n") else new + "\n") + \
            f"{DROPPED} = {sorted(cases)!r}   {SHADOW} failing cases whose other cases passed, deselected\n"
    return new


def _still_bound(tree: ast.Module, key: tuple[str, ...]) -> bool:
    """Whether a class of the file's top level binds key's test (Class, name) in its body or an in-file base's, not
    to None; True too where the file does not show it (a module's test: gone says; a nested class, a base from
    outside the file)."""
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    if len(key) != 2 or key[0] not in classes:
        return True
    seen: set[str] = set()

    def bound(c: str) -> bool:
        seen.add(c)
        last = {name: n for n in classes[c].body if (name := _name_of(n)) is not None}
        if key[1] in last:
            n = last[key[1]]
            return not (isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and n.value.value is None)
        for b in map(ast.unparse, classes[c].bases):
            if b in classes and classes[b].lineno < classes[c].lineno:
                if b not in seen and bound(b):
                    return True
            elif b not in _NO_TESTS:
                return True
        return False
    return bound(key[0])


_NORECURSE = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")   # pytest's default


def _collected_by_pytest(tests_dir: Path, rel: Path) -> bool:
    """Would `pytest <tests_dir>` collect this test_*.py? Not under pytest's default norecursedirs or in a venv."""
    d = tests_dir
    for part in rel.parts[:-1]:
        d = d / part
        if any(fnmatch.fnmatch(part, pat) for pat in _NORECURSE) or (d / "pyvenv.cfg").exists():
            return False
    return True


_DYNAMIC_IMPORT_RE = re.compile(r"\b(?:__import__|import_module|run_path|run_module|spec_from_file_location|"
                                r"SourceFileLoader|exec|execfile)\s*\(")
_IMPORT_RE = re.compile(r"^[ \t]*(?:from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+\(?([^\n#]*)|import[ \t]+([^\n#]+))",
                        re.MULTILINE)


def _local_imports(path: Path, by_name: dict[str, set[str]]) -> set[str] | None:
    """The suite's own modules a file imports (by top-level name, the way pytest's sys.path makes them
    importable), or None when it imports dynamically (importlib, runpy, exec): then it may load any of them.
    Read by pattern, not parsed (agent files run to megabytes of embedded IR): a match inside a string only
    adds a dependency, which costs a re-run, never a wrong reuse."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if _DYNAMIC_IMPORT_RE.search(text):
        return None
    deps: set[str] = set()
    for dots, mod, what, plain in _IMPORT_RE.findall(text):
        if plain:
            names = [a.strip().split()[0].split(".")[0] for a in plain.split(",") if a.strip()]
        else:
            names = [mod.split(".")[0]] if mod else []
            if dots:                                  # from . import x / from .x import y
                names += [a.strip().split()[0] for a in what.strip(" ()").split(",") if a.strip()]
        for n in names:
            deps |= by_name.get(n, set())
    return deps
