"""Exercise import, suite and decorator parsing through the Python CLI."""

import pytest


def test_imports_blocks_and_decorators_execute(run_cli):
    result = run_cli("-", stdin='''
import os.path as path, math
from math import (isqrt, factorial as fact,)
def decorate(obj):
    obj.answer = 42
    return obj
@decorate
class Example:
    def value(self): return self.answer
@decorate
def answer():
    return isqrt(fact(4) + 25)
assert path.basename('/a/b') == 'b'
assert math.sqrt(49) == answer() == 7
assert Example().value() == answer.answer == 42
print('imports, blocks and decorators verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "imports, blocks and decorators verified\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ("from math import sin as 3", "cannot use literal as import target"),
    ("from math import sin as", "invalid syntax"),
    ("import os.path as 3", "cannot use literal as import target"),
    ("import os.path as", "invalid syntax"),
    ("if True:\npass", "expected an indented block"),
    ("@\ndef f(): pass", "invalid syntax"),
    ("@decorator\ndef f():\npass", "expected an indented block"),
])
def test_invalid_import_block_and_decorator_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Error:" in result.stderr
    assert message in result.stderr


def test_import_and_decorator_parser_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading
fragments = [
    'from math import (sin, cos as c)',
    'import os.path as p, math',
    'from os.path import basename as b',
    '@decorator\ndef f(): pass',
]
sources = []
for depth in range(99):
    prefix = ''.join(' '*i + 'try:\n' for i in range(depth))
    suffix = ''.join(' '*i + 'except: pass\n' for i in reversed(range(depth)))
    for fragment in fragments:
        leaf = '\n'.join(' '*depth + line for line in fragment.splitlines()) + '\n'
        sources.append(prefix + leaf + suffix)
counts = [0, 0]
errors = []
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'bounded_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[0] += 1
            else:
                node = tree.body[0]
                while isinstance(node, ast.Try):
                    assert len(node.handlers) == 1
                    node = node.body[0]
                assert isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef))
                if isinstance(node, ast.FunctionDef):
                    assert [d.id for d in node.decorator_list] == ['decorator']
                counts[1] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
sizes = range(98304, 229377, 512)
for size in sizes:
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(sources) * len(sizes)
print('native stack recovery verified')
''', timeout=240)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "native stack recovery verified\n", ""), result.stderr


def test_parser_from_recursive_callbacks_on_small_stack(run_cli):
    result = run_cli("-c", r'''
import ast, threading
sources = []
for header in ('try:', 'class C:', 'def f():', 'if True:'):
    for depth in range(16):
        prefix = ''.join(' '*i + header + '\n' for i in range(depth))
        suffix = (''.join(' '*i + 'except: pass\n' for i in reversed(range(depth)))
                  if header == 'try:' else '')
        for fragment in ('from math import sin', 'import os.path',
                         '@deco\ndef f(): pass', '@deco\nclass C: pass'):
            leaf = '\n'.join(' '*depth + line for line in fragment.splitlines()) + '\n'
            source = prefix + leaf + suffix
            sources.append((source, depth, fragment))
class Descend:
    def __call__(self, depth, source):
        if depth:
            return self(depth - 1, source)
        return compile(source, 'callback_stack.py', 'exec', ast.PyCF_ONLY_AST)
descend = Descend()
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in range(151):
            for source, suite_depth, fragment in sources:
                try:
                    tree = descend(depth, source)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[0] += 1
                else:
                    node = tree.body[0]
                    for _ in range(suite_depth):
                        assert isinstance(node, (ast.Try, ast.ClassDef, ast.FunctionDef, ast.If))
                        node = node.body[0]
                    assert isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef))
                    if fragment.startswith('@'):
                        assert node.decorator_list[0].id == 'deco'
                    counts[1] += 1
        assert eval('6*7') == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in (98304, 131072, 163840):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == 3 * 151 * len(sources)
print('recursive callback recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "recursive callback recovery verified\n", ""), result.stderr


def test_parser_entry_checks_with_fine_thread_stack_sizes(run_cli):
    result = run_cli("-c", r'''
import ast, _thread
sources = []
for depth in range(16):
    prefix = ''.join(' '*i + 'try:\n' for i in range(depth))
    suffix = ''.join(' '*i + 'except: pass\n' for i in reversed(range(depth)))
    for fragment in ('@d\ndef f(): pass', '@d\nclass C: pass',
                     'from m import x', 'import m.n', 'from m.n import x'):
        leaf = '\n'.join(' '*depth + line for line in fragment.splitlines()) + '\n'
        sources.append(prefix + leaf + suffix)
errors = []
counts = [0, 0]
def worker(completed):
    try:
        for source in sources:
            try:
                tree = compile(source, 'fine_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[0] += 1
            else:
                assert isinstance(tree, ast.Module) and len(tree.body) == 1
                counts[1] += 1
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
    finally:
        completed.release()
sizes = range(81920, 131073, 16)
for size in sizes:
    _thread.stack_size(size)
    completed = _thread.allocate_lock()
    completed.acquire()
    _thread.start_new_thread(worker, (completed,))
    completed.acquire()
    completed.release()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(sizes) * len(sources)
assert eval('6*7') == 42
print('fine stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "fine stack recovery verified\n", ""), result.stderr


@pytest.mark.parametrize("fragment,message", [
    ("from math import (sin, cos as c)", None),
    ("import os.path as p, math", None),
    ("if True:\n pass", None),
    ("@deco\ndef f():\n pass", None),
    ("from math import sin as 3", "cannot use literal as import target"),
    ("import os.path as 3", "cannot use literal as import target"),
    ("if True:\npass", "expected an indented block"),
    ("@deco\ndef f():\npass", "expected an indented block"),
])
def test_parser_allocation_errors_and_recovery(run_cli, fragment, message):
    result = run_cli("-c", f'''
import ast, _testcapi
fragment = {fragment!r}
message = {message!r}
counts = [0, 0]
for width in range(65, 89):
    source = '[' + ','.join(['0'] * width) + ']\\n' + fragment
    if message is None:
        expected = ast.dump(ast.parse(source))
    for offset in range(750):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'allocation_parser.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            counts[0] += 1
        except ValueError as error:
            assert fragment == '@deco\\ndef f():\\n pass'
            assert str(error) == "field 'args' is required for FunctionDef"
            counts[0] += 1
        except SyntaxError as error:
            assert message is not None and message in error.msg, error.msg
            assert error.filename == 'allocation_parser.py'
            counts[1] += 1
        else:
            assert message is None
            assert ast.dump(tree) == expected
            counts[1] += 1
    assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
assert min(counts) > 0, counts
assert sum(counts) == 24 * 750
print('allocation recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""), result.stderr


def test_long_elif_chain_parser_limit_and_recovery(run_cli):
    result = run_cli("-c", r'''
import threading
errors = []
counts = [0, 0, 0]
def worker():
    try:
        for leaf in ('from math import sin', 'import os.path',
                     'from os.path import basename'):
            for length in (5900, 5950, 6000, 6050):
                source = 'if 0: pass\n' + ('elif 0: ' + leaf + '\n') * length
                try:
                    compile(source, 'elif_chain.py', 'exec')
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'recursion' in str(error).lower() or 'Stack overflow' in str(error)
                    counts[1] += 1
                else:
                    assert compile(source, 'elif_chain.py', 'exec').co_filename == 'elif_chain.py'
                    counts[2] += 1
        assert eval('6*7') == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
threading.stack_size(64 * 1024 * 1024)
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert counts[0] > 0 and counts[2] > 0 and sum(counts) == 12, counts
print('elif limit recovery verified')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "elif limit recovery verified\n", ""), result.stderr
