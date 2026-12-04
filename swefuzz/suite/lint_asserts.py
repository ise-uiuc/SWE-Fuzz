#!/usr/bin/env python3
"""Flag structurally weak pytest asserts (AST). Does not run tests."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


RC_NAMES = {"returncode", "rc", "exit_code", "exitcode", "status"}
RAISES = {
    "pytest.raises",
    "pytest.warns",
    "raises",
    "warns",
    "unittest.TestCase.assertRaises",
}


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _iter_test_funcs(tree: ast.AST) -> Iterable[ast.FunctionDef | ast.AsyncFunctionDef]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            yield node


def _has_raises(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.With):
            for item in node.items:
                expr = item.context_expr
                call = expr if isinstance(expr, ast.Call) else None
                name = _dotted(call.func) if call else _dotted(expr)
                if name in RAISES or name.endswith(".raises") or name.endswith(".warns"):
                    return True
        if isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name in RAISES or name.endswith(".raises"):
                return True
    return False


def _has_swallow(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if not node.body:
            return True
        if all(isinstance(stmt, ast.Pass) for stmt in node.body):
            return True
        if len(node.body) == 1 and isinstance(node.body[0], ast.Return) and node.body[0].value is None:
            return True
    return False


def _is_pass_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    stmts = list(fn.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    return bool(stmts) and all(isinstance(stmt, ast.Pass) for stmt in stmts)


def _is_trivially_true(test: ast.AST) -> bool:
    if isinstance(test, ast.Constant) and test.value is True:
        return True
    if isinstance(test, ast.Name) and test.id == "True":
        return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return any(_is_trivially_true(value) for value in test.values)
    return False


def _is_or_assert(test: ast.AST) -> bool:
    return isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or)


def _is_len_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"


def _is_len_bound(test: ast.AST) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not _is_len_call(test.left):
        return False
    return isinstance(test.ops[0], (ast.Gt, ast.GtE, ast.Lt, ast.LtE))


def _is_isdigit(test: ast.AST) -> bool:
    node: ast.AST = test
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        node = node.operand
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "isdigit"


def _is_isinstance(test: ast.AST) -> bool:
    return isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id == "isinstance"


def _is_pure_returncode(test: ast.AST) -> bool:
    node: ast.AST = test
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        node = node.operand
    if isinstance(node, ast.Compare) and node.ops:
        left = node.left
        if isinstance(left, ast.Attribute) and left.attr == "returncode":
            return True
        if isinstance(left, ast.Name) and left.id in RC_NAMES:
            return True
        return False
    if isinstance(node, ast.Attribute) and node.attr == "returncode":
        return True
    if isinstance(node, ast.Name) and node.id in RC_NAMES:
        return True
    return False


def _is_broad_membership(test: ast.AST) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.In):
        return False
    right = test.comparators[0]
    return isinstance(right, (ast.Tuple, ast.List, ast.Set)) and len(right.elts) >= 2


def _is_weak(test: ast.AST) -> bool:
    return (
        _is_trivially_true(test)
        or _is_pure_returncode(test)
        or _is_len_bound(test)
        or _is_isdigit(test)
        or _is_isinstance(test)
    )


def lint_function(fn: ast.FunctionDef | ast.AsyncFunctionDef, rel: str) -> list[dict[str, Any]]:
    asserts = [node for node in ast.walk(fn) if isinstance(node, ast.Assert)]
    tests = [node.test for node in asserts]
    raises = _has_raises(fn)
    findings: list[dict[str, Any]] = []

    def add(rule: str, severity: str, line: int, detail: str = "") -> None:
        findings.append(
            {
                "file": rel,
                "func": fn.name,
                "line": line,
                "rule": rule,
                "severity": severity,
                "detail": detail,
            }
        )

    if _is_pass_body(fn) and not asserts and not raises:
        add("pass_body", "HIGH", fn.lineno)
        return findings
    if not asserts and not raises:
        add("no_assertions", "HIGH", fn.lineno)
        return findings
    if _has_swallow(fn):
        add("try_except_swallow", "HIGH", fn.lineno)
    for node in asserts:
        if _is_trivially_true(node.test):
            add("trivially_true", "HIGH", node.lineno)
        if _is_or_assert(node.test):
            add("assertion_disjunction", "HIGH", node.lineno)
    if asserts and not raises and all(_is_pure_returncode(t) for t in tests):
        add("sole_returncode", "HIGH", asserts[0].lineno)
    if asserts and not raises and all(_is_weak(t) for t in tests):
        add("all_assertions_weak", "HIGH", asserts[0].lineno)
    if len(asserts) == 1 and not raises and _is_len_bound(tests[0]):
        add("weak_sole_assertion", "MED", asserts[0].lineno, "len(...) >/</>=/<= N")
    if asserts and not raises and all(_is_broad_membership(t) for t in tests):
        add("broad_membership", "MED", asserts[0].lineno)
    return findings


def lint_file(path: Path, root: Path) -> tuple[int, list[dict[str, Any]]]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    rel = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    findings: list[dict[str, Any]] = []
    count = 0
    for fn in _iter_test_funcs(tree):
        count += 1
        findings.extend(lint_function(fn, rel))
    return count, findings


def lint_dir(tests_dir: Path) -> dict[str, Any]:
    root = tests_dir.resolve()
    files = sorted(p for p in root.rglob("*.py") if p.name != "__init__.py")
    test_functions = 0
    findings: list[dict[str, Any]] = []
    for path in files:
        count, found = lint_file(path, root.parent if root.name == "agent_tests" else root)
        test_functions += count
        findings.extend(found)
    by_rule = dict(Counter(item["rule"] for item in findings))
    flagged = sorted({(item["file"], item["func"]) for item in findings})
    return {
        "test_functions": test_functions,
        "files": len(files),
        "flagged_tests": len(flagged),
        "finding_count": len(findings),
        "by_rule": by_rule,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tests_dir", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.tests_dir.is_dir():
        print(f"not a directory: {args.tests_dir}", file=sys.stderr)
        return 1
    report = lint_dir(args.tests_dir)
    if args.json:
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    print(f"tests={report['test_functions']}  flagged={report['flagged_tests']}  findings={report['finding_count']}")
    if report["by_rule"]:
        print("by_rule:", " ".join(f"{k}={v}" for k, v in sorted(report["by_rule"].items())))
    for item in report["findings"]:
        print(f"  [{item['severity']:4}] {item['rule']:24} {item['file']}:{item['line']}  {item['func']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
