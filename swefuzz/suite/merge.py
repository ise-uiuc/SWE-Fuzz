"""merge_r0: append a targeted unit's tests to test_r0.py, renaming clashes, rolling back a failing merge.
"""

from __future__ import annotations

import ast
import re
import tempfile
from pathlib import Path

from .runner import run_pytest
from .testfiles import DROPPED, _dropped, _set_dropped


def merge_r0(tests_dir: Path, src_name: str, dst_name: str, label: str, *, python: Path | None,
             repo: Path | None, tests_rel: str) -> int:
    """Move the tests of one targeted session (test_r0_temp.py) into the single
    test_r0.py: imports are added once, top-level names that clash with names
    already in test_r0.py are renamed (suffix _<label or n>) inside the block,
    and the block is appended under a comment header. If a python is given the
    merged file is run and, on failure, the merge is rolled back and the temp
    file kept as test_r0_<label>.py so nothing is lost."""
    src, dst = tests_dir / src_name, tests_dir / dst_name
    if not src.is_file():
        print(f"merge-r0: no {src_name}", flush=True)
        return 0
    text = src.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        print(f"merge-r0: {src_name} does not parse ({e}); kept as is", flush=True)
        return 0
    dst_text = dst.read_text(encoding="utf-8") if dst.is_file() else ""
    dst_names: set[str] = set()                    # every name the merged file already binds
    dst_bindings: dict[str, tuple[str, str]] = {}  # imported name -> (module, original name)
    dst_imports: set[str] = set()
    if dst_text:
        try:
            for node in ast.parse(dst_text).body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    dst_imports.add(ast.get_source_segment(dst_text, node) or "")
                    mod = node.module or "" if isinstance(node, ast.ImportFrom) else ""
                    for a in node.names:
                        if a.name == "*":          # a star import binds names this file never spells out
                            dst_names |= _module_names(tests_dir / f"{mod}.py")
                            continue
                        bound = a.asname or a.name.split(".")[0]
                        dst_bindings[bound] = (mod or a.name, a.name)
                        dst_names.add(bound)
                for n in _top_level_names(node):
                    dst_names.add(n)
        except SyntaxError:
            pass
    suffix = re.sub(r"[^A-Za-z0-9_]+", "_", label).strip("_") or "b"
    renames: dict[str, str] = {}

    def fresh(name: str) -> str:
        new = f"{name}_{suffix}"
        k = 2
        while new in dst_names or new in renames.values():
            new = f"{name}_{suffix}_{k}"
            k += 1
        return new

    lines = text.split("\n")
    imports: list[str] = []
    body_nodes: list[ast.stmt] = []
    dst_module = dst.stem
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mod = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
            # A session may import the earlier sessions' helpers from test_r0;
            # in the merged file those names are already defined here.
            if mod == dst_module or (isinstance(node, ast.Import) and any(a.name == dst_module for a in node.names)):
                continue
            aliases: list[str] = []
            for a in node.names:
                if a.name == "*":
                    aliases.append("*")
                    continue
                bound = a.asname or a.name.split(".")[0]
                if dst_bindings.get(bound) == (mod or a.name, a.name):
                    continue                       # the very same binding is already there
                if bound in dst_names:             # something else under a name in use: bind it aside
                    renames[bound] = fresh(bound)
                    aliases.append(f"{a.name} as {renames[bound]}")
                else:
                    dst_names.add(bound)
                    aliases.append(f"{a.name} as {a.asname}" if a.asname else a.name)
            if not aliases:
                continue
            stmt = (f"from {'.' * node.level}{node.module or ''} import " + ", ".join(aliases)
                    if isinstance(node, ast.ImportFrom) else "import " + ", ".join(aliases))
            if stmt not in imports and stmt not in dst_imports:
                imports.append(stmt)
        else:
            body_nodes.append(node)
    for node in body_nodes:                        # definitions of this block that clash
        for n in _top_level_names(node):
            if n == DROPPED:                       # one list of both files' cases: written below
                continue
            if n in dst_names or n in renames.values():
                renames[n] = fresh(n)
            else:
                dst_names.add(n)
    body_start = min((n.lineno for n in body_nodes), default=len(lines) + 1)
    # keep comments/docstring that precede the first body node but follow the imports
    first_import_end = max((n.end_lineno or n.lineno for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))), default=0)
    block = "\n".join(lines[max(first_import_end, 0):]).strip("\n")
    block = _rename_identifiers(block, renames)
    header = f"# ---- targeted: {label} ----" if label else "# ---- targeted ----"
    doc = ast.get_docstring(tree)
    if doc:                                   # the session's module docstring survives as a comment
        header += "\n" + "\n".join(f"# {ln}" for ln in doc.strip().splitlines())
    merged = dst_text.rstrip("\n")
    if imports:
        merged = (merged + "\n\n" if merged else "") + "\n".join(imports) + "\n"
    merged = merged + ("\n\n" if merged.strip() else "") + header + "\n" + block + "\n"
    # drop-fail's lists: the session's cases under its defs' new names, test_r0's as they are; the merge check
    # below then runs neither file's failing cases, nor deselects a test_r0 case of a name the session's def had
    src_cases, dst_cases = _dropped(text), _dropped(dst_text) if dst_text else frozenset()
    if src_cases and dst_cases is not None:
        head = lambda c: c.split("[", 1)[0].split("::")[0]   # noqa: E731
        try:
            merged = _set_dropped(merged, set(dst_cases) | {renames.get(head(c), head(c)) + c[len(head(c)):]
                                                            for c in src_cases})
        except SyntaxError:
            pass                                   # test_r0.py does not parse: the merge check rolls it back
    backup = dst_text
    dst.write_text(merged, encoding="utf-8")
    if python is not None and repo is not None:
        with tempfile.TemporaryDirectory(prefix="merge-r0-") as tmp:
            rc = run_pytest(repo, [f"{tests_rel}/{dst_name}"], python, Path(tmp), coverage=False).returncode
        if rc not in (0, 5):                  # 5 = no tests collected
            dst.write_text(backup, encoding="utf-8") if backup else dst.unlink()
            keep = tests_dir / f"test_r0_{suffix}.py"
            src.replace(keep)
            print(f"merge-r0: merged file failed ({rc}); rolled back, kept {keep.name}", flush=True)
            return 0
    src.unlink()
    print(f"merge-r0: appended {len(body_nodes)} top-level statements from {src_name} to {dst_name}"
          + (f", renamed {len(renames)}" if renames else ""), flush=True)
    return 0


def _rename_identifiers(text: str, renames: dict[str, str]) -> str:
    """Rename names in code only: a token-level pass, so dict keys, strings and
    comments that happen to spell a renamed helper are left alone."""
    if not renames:
        return text
    import io, tokenize
    lines = text.split("\n")
    edits: list[tuple[int, int, int, str]] = []
    prev_op = ""
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.NAME and tok.string in renames and prev_op != ".":
                edits.append((tok.start[0] - 1, tok.start[1], tok.end[1], renames[tok.string]))
            if tok.type == tokenize.OP:
                prev_op = tok.string
            elif tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT):
                prev_op = ""
    except (tokenize.TokenError, IndentationError):
        return text                                # unparsable: leave it to the merge check
    for row, col_start, col_end, new in sorted(edits, reverse=True):
        line = lines[row]
        lines[row] = line[:col_start] + new + line[col_end:]
    return "\n".join(lines)


def _module_names(path: Path) -> set[str]:
    """Top-level public names of a module, for resolving what a star import brings in."""
    if not path.is_file():
        return set()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return set()
    for node in tree.body:                        # an explicit __all__ wins
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__all__" for t in node.targets):
            if isinstance(node.value, (ast.List, ast.Tuple)):
                return {e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    names: set[str] = set()
    for node in tree.body:
        names |= {n for n in _top_level_names(node) if not n.startswith("_")}
    return names


def _top_level_names(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    names: list[str] = []
    if isinstance(node, ast.Assign):
        for t in node.targets:
            names.extend(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
        names.append(node.target.id)
    return names
