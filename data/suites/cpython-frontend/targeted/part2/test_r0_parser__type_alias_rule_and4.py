"""Exercise expression parsing through the interpreter command line."""

import pytest


def test_alias_and_expression_semantics(run_cli):
    result = run_cli("-", stdin='''
type Alias[T] = list[T] | None
assert Alias.__name__ == 'Alias'
assert Alias.__type_params__[0].__name__ == 'T'
assert str(Alias.__value__) == 'list[T] | None'
events = []
def value(x):
    events.append(x)
    return x
assert (value(3) and value(0) and value(9)) == 0
assert events == [3, 0]
assert not False and not not True
assert 1 < 2 <= 2 != 3
assert (1 | 2 | 8) == 11
assert (1 | 2) < 4
print('expressions verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "expressions verified\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ("type Alias =", "invalid syntax"),
    ("type Alias[] = int", "Type parameter list cannot be empty"),
    ("a and", "invalid syntax"),
    ("not", "invalid syntax"),
    ("a <", "invalid syntax"),
    ("a || b", "Maybe you meant 'or' or '|' instead of '||'?"),
    ("a | | b", "invalid syntax"),
    ("a <> b", "Maybe you meant '!=' instead of '<>'?"),
    ("a and b; [1 2]", "Perhaps you forgot a comma?"),
    ("not a; [1 2]", "Perhaps you forgot a comma?"),
    ("a < b; [1 2]", "Perhaps you forgot a comma?"),
])
def test_invalid_expression_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError:" in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("fragment", [
    "type Alias = int", "a and b", "not a", "a < b", "a | b",
])
def test_expression_arena_allocation_recovery(run_cli, fragment):
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
for width in range(65, 137):
    source = '[' + ','.join(['0'] * width) + ']\\n' + {fragment!r} + '\\n'
    expected = ast.dump(ast.parse(source).body[-1], include_attributes=True)
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'expressions.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        except ValueError as error:
            assert {fragment!r} == 'type Alias = int'
            assert str(error) == "field 'name' is required for TypeAlias"
            failures += 1
        else:
            assert len(tree.body) == 2
            assert len(tree.body[0].value.elts) == width
            assert ast.dump(tree.body[-1], include_attributes=True) == expected
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""), result.stderr


def test_type_alias_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading
errors = []
counts = [0, 0]
sources = []
for depth in range(99):
    prefix = ''.join(' '*i + 'try:\n' for i in range(depth))
    suffix = ''.join(' '*i + 'except: pass\n' for i in reversed(range(depth)))
    sources.append(prefix + ' '*depth + 'type Alias = int\n' + suffix)
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'stack_alias.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error) and 'ast construction' in str(error)
                counts[0] += 1
            else:
                node = tree.body[0]
                while isinstance(node, ast.Try):
                    node = node.body[0]
                assert isinstance(node, ast.TypeAlias)
                assert node.name.id == 'Alias'
                counts[1] += 1
            assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in range(98304, 196609, 1024):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(sources) * len(range(98304, 196609, 1024))
print('stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovery verified\n", ""), result.stderr
