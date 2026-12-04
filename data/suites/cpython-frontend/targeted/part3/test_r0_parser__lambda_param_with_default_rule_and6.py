"""CLI coverage for lambda parameters, f-strings, and assignment targets."""

import pytest


def test_parameter_fstring_and_target_semantics(run_cli):
    result = run_cli("-", stdin='''
import ast
assert (lambda x=6, y=7: x*y)() == 42
assert (lambda x=42: x)() == 42
assert (lambda *, x=6, y=7: x*y)() == 42
assert (lambda *args, x, y=7: x*y)(x=6) == 42
assert (lambda **kw: kw)(answer=42) == {'answer': 42}
value = 42
assert f"literal {value!r} {value!s} {value!a}" == 'literal 42 42 42'
assert f"{value=}" == 'value=42'
assert f"{value=!r:>4}" == 'value=  42'
assert f"{value:{4}}" == '  42'
assert f"{{literal}}" == '{literal}'
class Box: pass
box = Box()
items = [0, 0, 0]
box.answer, items[0], (a, *rest) = 42, 7, [1, 2, 3]
assert (box.answer, items, a, rest) == (42, [7, 0, 0], 1, [2, 3])
tree = ast.parse('lambda *, x=6, y=7: x*y', mode='eval')
assert [arg.arg for arg in tree.body.args.kwonlyargs] == ['x', 'y']
assert [node.value for node in tree.body.args.kw_defaults] == [6, 7]
print('semantics verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "semantics verified\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ('lambda a=1,b: a', 'parameter without a default follows parameter with a default'),
    ('lambda *, a=: a', 'invalid syntax'),
    ('f"{}"', "valid expression required before '}'"),
    ('f"{x!q}"', 'invalid conversion character'),
    ('f"{x!repr}"', 'invalid conversion character'),
    ('f"{x! r}"', 'conversion type must come right after the exclamation mark'),
    ('f"{x$}"', "expecting '=', or '!', or ':', or '}'"),
    ('f"{x=;}"', "expecting '!', or ':', or '}'"),
    ('f"{x!}"', 'missing conversion character'),
    ('f"{x!r; }"', "expecting ':' or '}'"),
    ('f"{x:abc"', "expecting '}', or format specs"),
    ('f"{x', "'{' was never closed"),
    ('1 = value', 'cannot assign to literal'),
    ('f() = value', 'cannot assign to function call'),
])
def test_parser_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError:" in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("fragment", [
    'lambda a=1, b=2: a+b',
    'lambda *, a=1, b=2: a+b',
    'lambda *args, a, b=2: a+b',
    'f"text {value=!r:>{width}} tail"',
    'a, obj.attr, items[0], (b, *rest) = values',
])
def test_parser_allocation_failure_recovery(run_cli, fragment):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for width in range(65, 137):
    source = '[' + ','.join(['0'] * width) + ']\n' + {fragment!r} + '\n'
    expected = ast.dump(ast.parse(source).body[-1], include_attributes=True)
    for offset in range(650):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                source, 'parser_actions.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == 2
            assert [node.value for node in tree.body[0].value.elts] == [0]*width
            assert ast.dump(tree.body[-1], include_attributes=True) == expected
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""), result.stderr


def test_parser_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading
fragments = [
    'lambda a=1,b=2:a+b', 'lambda *,a=1,b=2:a+b',
    'lambda *args,a,b=2:a+b', 'lambda **kw:kw',
    'f"literal {value=!r}"', 'f"{value!s:>{width}}"',
    'a,obj.attr,items[0] = values',
]
sources = []
for depth in range(99):
    prefix = ''.join(' '*i+'try:\n' for i in range(depth))
    suffix = ''.join(' '*i+'except: pass\n' for i in reversed(range(depth)))
    for fragment in fragments:
        sources.append(prefix+' '*depth+fragment+'\n'+suffix)
errors = []
counts = [0, 0]
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'native_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[0] += 1
            else:
                assert isinstance(tree, ast.Module)
                assert tree.body
                counts[1] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in range(98304, 196609, 512):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == len(sources)*len(range(98304,196609,512))
print('native stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "native stack recovery verified\n", ""), result.stderr


def test_parser_level_limit_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(50000)
threading.stack_size(33554432)
errors = []
counts = [0, 0]
fragments = [
    'lambda a=1,b=2:a+b', 'lambda *,a=1,b=2:a+b',
    'lambda **kw:kw', 'f"literal {value!r}"',
]
def worker():
    try:
        for depth in range(5880, 6010):
            prefix = 'if 0: pass\n'+'elif 0: pass\n'*depth+'else: '
            for fragment in fragments:
                try:
                    tree = compile(prefix+fragment, 'level_limit.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[0] += 1
                else:
                    assert isinstance(tree.body[0], ast.If)
                    counts[1] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == 130*len(fragments)
print('level limit recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "level limit recovery verified\n", ""), result.stderr


def test_nested_lambda_and_conversion_stack_limits(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(50000)
threading.stack_size(33554432)
errors = []
counts = [0, 0]
leaves = ['lambda a=1,b=2:a+b', 'lambda *,a=1,b=2:a+b',
          'lambda *args,a,b=2:a+b', 'lambda **kw:kw',
          'f"literal {value=!r}"', 't"{value!r}"']
def worker():
    try:
        cases = [
            ('lambda: ', '', [0, *range(2920,3010)]),
            ('lambda a=', ':a', [0, *range(570,780)]),
            ('x if x else ', '', [0, *range(2920,3010)]),
        ]
        for prefix, suffix, depths in cases:
            for depth in depths:
                for leaf in leaves:
                    source = prefix*depth+leaf+suffix*depth
                    try:
                        tree = compile(source, 'nested_lambda.py', 'eval', ast.PyCF_ONLY_AST)
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[0] += 1
                    except RecursionError as error:
                        assert 'Stack overflow' in str(error), str(error)
                        counts[0] += 1
                    else:
                        assert isinstance(tree, ast.Expression)
                        assert isinstance(tree.body, (ast.Lambda, ast.IfExp, ast.JoinedStr, ast.TemplateStr))
                        counts[1] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == (91+211+91)*len(leaves)
print('nested stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "nested stack recovery verified\n", ""), result.stderr


def test_diagnostic_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading
fragments = [
    ('lambda a=1,b:a', 'parameter without a default'),
    ('lambda a,/,b,/:a', '/ may appear only once'),
    ('lambda a=1,b=2,c:a', 'parameter without a default'),
    ('lambda *,a=1,*b:a', '* may appear only once'),
    ('lambda *a=1:a', 'var-positional parameter cannot have default value'),
    ('lambda **kw=1:kw', 'var-keyword parameter cannot have default value'),
    ('lambda a,*,b,/:a', '/ must be ahead of *'),
    ('f"{value!q}"', 'invalid conversion character'),
    ('f"{value! r}"', 'conversion type must come right after'),
]
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in range(99):
            prefix = ''.join(' '*i+'try:\n' for i in range(depth))
            suffix = ''.join(' '*i+'except: pass\n' for i in reversed(range(depth)))
            for fragment, message in fragments:
                source = prefix+' '*depth+fragment+'\n'+suffix
                try:
                    compile(source, 'diagnostic_stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[0] += 1
                except SyntaxError as error:
                    assert error.filename == 'diagnostic_stack.py'
                    assert message in error.msg, (fragment, error.msg)
                    counts[1] += 1
                else:
                    raise AssertionError('invalid syntax accepted')
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in [98304, 131072, 196608]:
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
assert sum(counts) == 3*99*len(fragments)
print('diagnostic stack recovery verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "diagnostic stack recovery verified\n", ""), result.stderr
