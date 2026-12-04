"""CLI regressions for import, start-rule, and match-subject parsing."""

import pytest


def test_imports_eval_and_match_execute(run_cli):
    result = run_cli("-", stdin='''
import os.path as path, math as maths
from math import (isqrt, factorial as fact,)
assert path.basename('/a/b') == 'b'
assert maths.sqrt(49) == isqrt(49) == 7
assert fact(4) == 24
assert eval('6 * 7\\n\\n') == 42
for source in ('match 1, 2:\\n case (1, 2): answer=42',
               'match 42,:\\n case (answer,): pass',
               'match 42:\\n case answer: pass'):
    namespace = {}
    exec(source, namespace)
    assert namespace['answer'] == 42
print('semantics verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "semantics verified\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ("from math import sin as", "invalid syntax"),
    ("from math import sin as 3", "cannot use literal as import target"),
    ("from math import sin,", "trailing comma not allowed"),
    ("from math import sin.foo", "invalid syntax"),
    ("import math as", "invalid syntax"),
    ("match 1, 2:\\n case _: pass\\n[1 2]", "Perhaps you forgot a comma?"),
])
def test_parser_diagnostics(run_cli, source, message):
    result = run_cli("-c", source.replace("\\n", "\n"))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError:" in result.stderr
    assert message in result.stderr


def test_interactive_cli_recovers_after_invalid_import(run_cli):
    result = run_cli("-q", "-i", stdin=(
        "from math import sin as\n"
        "from math import isqrt as root\n"
        "root(1764)\n"
        "\n"))
    assert result.exit_code == 0
    assert result.stdout == "42\n"
    assert "SyntaxError: invalid syntax" in result.stderr
    assert ">>> " in result.stderr


@pytest.mark.parametrize("mode,fragment", [
    ("exec", "from math import sin, cos as c\n"),
    ("exec", "import os.path as p, math\n"),
    ("exec", "match 1, 2:\n case _: pass\n"),
    ("exec", "match 1,:\n case _: pass\n"),
    ("eval", "6*7"),
    ("single", "6*7\n"),
])
def test_parser_allocation_failure_recovery(run_cli, mode, fragment):
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
for width in range(65, 137):
    padding = '[' + ','.join(['0'] * width) + ']'
    if {mode!r} == 'eval':
        source = padding + ', (' + {fragment!r} + ')'
    elif {mode!r} == 'single':
        source = padding + '; ' + {fragment!r}
    else:
        source = padding + '\\n' + {fragment!r}
    expected = ast.dump(compile(source, 'parser_actions.py', {mode!r}, ast.PyCF_ONLY_AST))
    for offset in range(650):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'parser_actions.py', {mode!r}, ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == expected
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""), result.stderr


@pytest.mark.parametrize("fragment", [
    "from math import (sin, cos as c)",
    "from math import sin, cos as c",
    "import os.path as p, math",
    "match 1, 2:\n case _: pass",
])
def test_statement_native_stack_recovery(run_cli, fragment):
    result = run_cli("-c", f'''
import ast, threading
errors = []
counts = [0, 0]
sources = []
for depth in range(99):
    prefix = ''.join(' '*i + 'try:\\n' for i in range(depth))
    suffix = ''.join(' '*i + 'except: pass\\n' for i in reversed(range(depth)))
    leaf = '\\n'.join(' '*depth + line for line in {fragment!r}.splitlines()) + '\\n'
    sources.append(prefix + leaf + suffix)
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'stack_statements.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[0] += 1
            else:
                node = tree.body[0]
                while isinstance(node, ast.Try):
                    node = node.body[0]
                assert type(node).__name__ in ('Import', 'ImportFrom', 'Match')
                counts[1] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in range(98304, 229377, 512):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(sources) * len(range(98304, 229377, 512))
print('stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovery verified\n", ""), result.stderr


def test_start_rules_on_bounded_callback_stack(run_cli):
    result = run_cli("-c", '''
import ast, threading
errors = []
counts = [0, 0]
class CompileAtDepth:
    def __call__(self, depth, mode):
        if depth:
            return self(depth - 1, mode)
        return compile('6*7', 'callback_stack.py', mode, ast.PyCF_ONLY_AST)
descend = CompileAtDepth()
def worker():
    try:
        for depth in range(121):
            for mode, expected in [('eval', ast.Expression), ('single', ast.Interactive), ('exec', ast.Module)]:
                try:
                    tree = descend(depth, mode)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[0] += 1
                else:
                    assert isinstance(tree, expected)
                    counts[1] += 1
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in range(98304, 196609, 1024):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(range(98304, 196609, 1024)) * 121 * 3
assert eval('6*7') == 42
print('callback recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "callback recovery verified\n", ""), result.stderr


