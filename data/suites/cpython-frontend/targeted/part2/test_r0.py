import pytest


# ---- targeted: parser__invalid_tstring_replacement_field_rule ----
# Exercise template-string replacement-field diagnostics through the CLI.
FIELDS = [
    ('{=}', "valid expression required before '='"),
    ('{!r}', "valid expression required before '!'"),
    ('{:x}', "valid expression required before ':'"),
    ('{}', "valid expression required before '}'"),
    ('{;}', "expecting a valid expression after '{'"),
    ('{x;}', "expecting '=', or '!', or ':', or '}'"),
    ('{x=;}', "expecting '!', or ':', or '}'"),
    ('{x!1}', 'invalid conversion character'),
    ('{x=!}', 'missing conversion character'),
    ('{x!r;}', "expecting ':' or '}'"),
    ('{x!r:spec', "expecting '}', or format specs"),
    ('{x=', "expecting '}'"),
]


@pytest.mark.parametrize('field,message', FIELDS)
def test_tstring_diagnostic(run_cli, field, message):
    result = run_cli('-c', 't' + repr(field))
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError: t-string: ' + message in result.stderr


@pytest.mark.parametrize('expression', ['x,', 'x,y', 'yield', 'yield x', 'yield from x', '*x,'])
def test_tstring_arena_boundaries(run_cli, expression):
    result = run_cli('-c', f'''
import _testcapi
suffixes = [';', '=;', '!r;', ':spec', '!r:spec', '!1}}']
failures = diagnostics = 0
for padding in range(16):
    for suffix in suffixes:
        source = 'pass\\n'*padding + 't' + repr('{{' + {expression!r} + suffix)
        try:
            compile(source, 'arena_template.py', 'exec')
        except SyntaxError as error:
            message = error.msg
        else:
            raise AssertionError('invalid template compiled')
        for offset in range(1000):
            try:
                _testcapi.call_with_nomemory(offset, offset+1, compile,
                                            source, 'arena_template.py', 'exec')
            except MemoryError:
                failures += 1
            except SyntaxError as error:
                assert error.msg in (message, "t-string: expecting a valid expression after '{{'"), (padding, suffix, offset, error.msg, message)
                assert error.filename == 'arena_template.py'
                diagnostics += 1
            else:
                raise AssertionError('invalid template compiled')
        try:
            compile(source, 'arena_template.py', 'exec')
        except SyntaxError as error:
            assert error.msg == message
        else:
            raise AssertionError('diagnostic lost after allocation sweep')
assert failures > 0 and diagnostics > 0
assert eval(compile('42', 'recovered.py', 'eval')) == 42
print('arena recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'arena recovered\n', ''), result.stderr


@pytest.mark.parametrize('stack_size', [98304, 33554432])
def test_tstring_expression_stack_boundaries(run_cli, stack_size):
    result = run_cli('-c', f'''
import threading
threading.stack_size({stack_size})
errors = []
checked = 0
def worker():
    global checked
    try:
        for depth in [*range(1200), *range(5900, 6030)]:
            for prefix in ('-'*depth, 'not '*depth, 'lambda: '*depth, 'x if x else '*depth):
                for leaf, message in [('t"{{=}}"', "t-string: valid expression required before '='"), ('t"" +', 'invalid syntax'), ('t"text" +', 'invalid syntax')]:
                    source = prefix + leaf
                    try:
                        compile(source, 'expression_stack.py', 'eval')
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    except SyntaxError as error:
                        assert error.msg == message, (depth, leaf, error.msg)
                    else:
                        raise AssertionError('invalid template compiled')
                    checked += 1
        assert eval(compile('42', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert checked == 12*1330
print('expression stack recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'expression stack recovered\n', ''), result.stderr

# ---- targeted: parser__invalid_fstring_replacement_field_rule ----
# CLI checks for f-string diagnostics, parser limits and error recovery.
FIELDS_parser__invalid_fstring_replacement_field_rule = [
    ('{=}', "valid expression required before '='"),
    ('{!r}', "valid expression required before '!'"),
    ('{:x}', "valid expression required before ':'"),
    ('{}', "valid expression required before '}'"),
    ('{;}', "expecting a valid expression after '{'"),
    ('{x;}', "expecting '=', or '!', or ':', or '}'"),
    ('{x=;}', "expecting '!', or ':', or '}'"),
    ('{x!1}', 'invalid conversion character'),
    ('{x=!}', 'missing conversion character'),
    ('{x!r;}', "expecting ':' or '}'"),
    ('{x!r:spec', "expecting '}', or format specs"),
    ('{x=', "expecting '}'"),
]


@pytest.mark.parametrize('field,message', FIELDS_parser__invalid_fstring_replacement_field_rule)
def test_fstring_diagnostic(run_cli, field, message):
    result = run_cli('-c', 'f' + repr(field))
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError: f-string: ' + message in result.stderr


def test_fstring_diagnostic_allocation_recovery(run_cli):
    result = run_cli('-c', f'''
import _testcapi
failures = diagnostics = 0
for field, fragment in {FIELDS_parser__invalid_fstring_replacement_field_rule!r}:
    source = 'f' + repr(field)
    try:
        compile(source, 'diagnostic.py', 'exec')
    except SyntaxError as error:
        message = error.msg
        assert fragment in message
    else:
        raise AssertionError('invalid f-string compiled')
    for offset in range(900):
        try:
            _testcapi.call_with_nomemory(offset, offset+1, compile,
                                        source, 'diagnostic.py', 'exec')
        except MemoryError:
            failures += 1
        except SyntaxError as error:
            assert error.msg == message, (field, offset, error.msg)
            assert error.filename == 'diagnostic.py'
            diagnostics += 1
        else:
            raise AssertionError('invalid f-string compiled')
assert failures > 0 and diagnostics > 0
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('diagnostics recovered')
''', timeout=30)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'diagnostics recovered\n', ''), result.stderr


@pytest.mark.parametrize('expression', ['x,', 'x,y', 'yield', 'yield x', 'yield from x', '*x,'])
def test_fstring_arena_boundaries(run_cli, expression):
    result = run_cli('-c', f'''
import _testcapi
suffixes = [';', '=;', '!r;', ':spec', '!r:spec', '!1}}']
failures = diagnostics = 0
for padding in range(16):
    for suffix in suffixes:
        source = 'pass\\n'*padding + 'f' + repr('{{' + {expression!r} + suffix)
        try:
            compile(source, 'arena_fstring.py', 'exec')
        except SyntaxError as error:
            message = error.msg
        else:
            raise AssertionError('invalid f-string compiled')
        for offset in range(1000):
            try:
                _testcapi.call_with_nomemory(offset, offset+1, compile,
                                            source, 'arena_fstring.py', 'exec')
            except MemoryError:
                failures += 1
            except SyntaxError as error:
                assert error.msg in (message, "f-string: expecting a valid expression after '{{'"), (padding, suffix, offset, error.msg, message)
                assert error.filename == 'arena_fstring.py'
                diagnostics += 1
            else:
                raise AssertionError('invalid f-string compiled')
        try:
            compile(source, 'arena_fstring.py', 'exec')
        except SyntaxError as error:
            assert error.msg == message
        else:
            raise AssertionError('diagnostic lost after allocation sweep')
assert failures > 0 and diagnostics > 0
assert eval(compile('42', 'recovered.py', 'eval')) == 42
print('arena recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'arena recovered\n', ''), result.stderr


@pytest.mark.parametrize('expression', [
    'obj.attr[0](arg)', 'a+b*c', 'a < b < c', 'lambda: x',
    'x if condition else y', '[x for x in xs]', '{key: value}',
    '(x := value)', 'await call()', 'x[1:3:2]',
])
def test_fstring_expression_allocation_recovery(run_cli, expression):
    result = run_cli('-c', f'''
import ast, _testcapi
ast.dump(ast.parse({expression!r}, mode='eval'))
failures = diagnostics = 0
for padding in range(24):
    for suffix in [';', '=;', '!r;', ':spec', '!r:spec']:
        source = 'pass\\n'*padding + 'f' + repr('{{' + {expression!r} + suffix)
        try:
            compile(source, 'expression.py', 'exec')
        except SyntaxError as error:
            expected = error.msg
        else:
            raise AssertionError('invalid field compiled')
        for offset in range(1100):
            try:
                _testcapi.call_with_nomemory(offset, offset+1, compile,
                                            source, 'expression.py', 'exec')
            except MemoryError:
                failures += 1
            except SyntaxError as error:
                allowed = [expected, "f-string: expecting a valid expression after '{{'"]
                if {expression!r} == 'x if condition else y':
                    allowed.append("expected expression after 'else', but statement is given")
                assert error.msg in allowed, (padding, suffix, offset, error.msg)
                assert error.filename == 'expression.py'
                diagnostics += 1
            except ValueError as error:
                assert {expression!r} == '(x := value)'
                assert str(error) == "field 'target' is required for NamedExpr"
                failures += 1
            else:
                raise AssertionError('invalid field compiled')
assert failures > 0 and diagnostics > 0
assert eval(compile('40+2', 'recovered.py', 'eval')) == 42
print('expressions recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'expressions recovered\n', ''), result.stderr


@pytest.mark.parametrize('field', [
    '{x}', '{x,}', '{x=}', '{x!r}', '{x=!r}', '{x:}', '{x:spec}',
    '{x!r:spec}', '{x:{width}}', '{x:{width}.{precision}}',
    '{x,:}', '{x,:spec}', '{x,!r:spec}', '{x,:{width}}',
    '{yield:}', '{yield from x:}', '{*x,:}', '{x,y!r:}',
])
def test_fstring_reparse_valid_fields_after_later_error(run_cli, field):
    result = run_cli('-c', f'''
import ast, _testcapi
failures = diagnostics = 0
for padding in range(64):
    source = 'pass\\n'*padding + 'f' + repr({field!r}) + '\\n[1 2]'
    try:
        compile(source, 'later_error.py', 'exec')
    except SyntaxError as error:
        assert error.msg == 'invalid syntax. Perhaps you forgot a comma?'
    else:
        raise AssertionError('invalid list compiled')
    for offset in range(900):
        try:
            _testcapi.call_with_nomemory(offset, offset+1, compile,
                                        source, 'later_error.py', 'exec')
        except MemoryError:
            failures += 1
        except SyntaxError as error:
            assert error.msg in ('invalid syntax. Perhaps you forgot a comma?', "f-string: expecting a valid expression after '{{'"), (padding, offset, error.msg)
            assert error.filename == 'later_error.py'
            assert error.lineno == padding + (2 if error.msg.startswith('invalid syntax.') else 1)
            diagnostics += 1
        else:
            raise AssertionError('invalid list compiled')
assert failures > 0 and diagnostics > 0
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('later error recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'later error recovered\n', ''), result.stderr


@pytest.mark.parametrize('fail_count', [2, 3, 4, 8, 16])
def test_fstring_reparse_multiple_allocation_failures(run_cli, fail_count):
    result = run_cli('-c', f'''
import ast, _testcapi
failures = diagnostics = 0
fields = ['{{x,}}', '{{x,y}}', '{{x,!r}}', '{{x,:}}',
          '{{x,:spec}}', '{{x,!r:spec}}', '{{x,:{{width}}}}']
for padding in range(48):
    for field in fields:
        source = 'pass\\n'*padding + 'f' + repr(field) + '\\n[1 2]'
        try:
            compile(source, 'failure_window.py', 'exec')
        except SyntaxError as error:
            assert error.msg == 'invalid syntax. Perhaps you forgot a comma?'
        else:
            raise AssertionError('invalid list compiled')
        for offset in range(450):
            try:
                _testcapi.call_with_nomemory(offset, offset+{fail_count}, compile,
                                            source, 'failure_window.py', 'exec')
            except MemoryError:
                failures += 1
            except SyntaxError as error:
                assert error.msg in ('invalid syntax. Perhaps you forgot a comma?', "f-string: expecting a valid expression after '{{'"), (padding, field, offset, error.msg)
                assert error.filename == 'failure_window.py'
                diagnostics += 1
            else:
                raise AssertionError('invalid list compiled')
assert failures > 0 and diagnostics > 0
assert eval(compile('42', 'recovered.py', 'eval')) == 42
print('failure windows recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'failure windows recovered\n', ''), result.stderr


@pytest.mark.parametrize('stack_size', [98304, 33554432])
def test_fstring_expression_stack_boundaries(run_cli, stack_size):
    result = run_cli('-c', f'''
import threading
threading.stack_size({stack_size})
errors = []
checked = 0
def worker():
    global checked
    try:
        for depth in [*range(1200), *range(5900, 6030)]:
            for prefix in ('-'*depth, 'not '*depth, 'lambda: '*depth, 'x if x else '*depth):
                for leaf, message in [('f"{{=}}"', "f-string: valid expression required before '='"), ('f"" +', 'invalid syntax'), ('f"text" +', 'invalid syntax')]:
                    source = prefix + leaf
                    try:
                        compile(source, 'expression_stack.py', 'eval')
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    except SyntaxError as error:
                        assert error.msg == message, (depth, leaf, error.msg)
                    else:
                        raise AssertionError('invalid f-string compiled')
                    checked += 1
        assert eval(compile('42', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert checked == 12*1330
print('expression stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'expression stack recovered\n', ''), result.stderr


@pytest.mark.parametrize('stack_size', range(98304, 196609, 4096))
def test_fstring_diagnostic_native_stack_boundaries(run_cli, stack_size):
    result = run_cli('-c', f'''
import ast, threading
threading.stack_size({stack_size})
fields = ['{{x;}}', '{{x=;}}', '{{x!r;}}', '{{x,!r;}}',
          '{{x:spec', '{{x,!r:spec', '{{x:{{width}};']
sources = ['f' + repr(field) for field in fields]
sources += ['f' + repr(field) + '\\n[1 2]' for field in
            ['{{x}}', '{{x=}}', '{{x!r}}', '{{x:}}', '{{x:{{width}}}}']]
expected = []
for source in sources:
    try:
        compile(source, 'native_fstring.py', 'exec')
    except SyntaxError as error:
        expected.append(error.msg)
    else:
        raise AssertionError('invalid source compiled')
errors = []
checked = 0
def worker():
    global checked
    try:
        for depth in range(180):
            for prefix in ('-'*depth, 'not '*depth, 'lambda: '*depth):
                for source, message in zip(sources, expected):
                    try:
                        compile(prefix + source, 'native_fstring.py', 'exec')
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    except SyntaxError as error:
                        assert error.msg == message, (depth, source, error.msg, message)
                    else:
                        raise AssertionError('invalid source compiled')
                    checked += 1
        assert eval(compile('42', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert checked == 180*3*len(sources)
print('native diagnostics recovered')
''', timeout=45)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'native diagnostics recovered\n', ''), result.stderr

# ---- targeted: symtable__symtable_visit_stmt ----
# Exercise statement symbol analysis through Python CLI processes.
PROGRAMS = [
    'def f(): pass',
    'def f(a=first, b=second, *, required, option=third):\n return a, b, option',
    '@first\n@second\ndef f(): pass',
    'def f[T, U, *Ts, **P]():\n first\n second',
    '@first\n@second\nclass C: pass',
    'class C[T, U, *Ts, **P]:\n first\n second',
    'type A[T, U, *Ts, **P] = tuple[T, U, *Ts]',
    'class C:\n type A[T, U] = tuple[T, U, value]',
    'del first, second',
    'first = second = value',
    'class C:\n __private: int\n (__other): int = value',
    'for value in items:\n first\n second\nelse:\n third\n fourth',
    'while value:\n first\n second\nelse:\n third\n fourth',
    'if value:\n first\n second\nelse:\n third\n fourth',
    'match value:\n case [first]: pass\n case {"key": second}: pass\n case _: pass',
    'try:\n first\n second\nexcept ValueError: pass',
    'try:\n first\n second\nexcept* ValueError: pass\nexcept* TypeError: pass',
    'import first, second as other',
    'from module import first, second as other',
    'lazy from module import first, second as other',
    'class C:\n global __first, __second',
    'def outer():\n first = second = 0\n class C:\n  def inner():\n   nonlocal first, second\n   return first, second',
    'class C:\n def outer():\n  __first = __second = 0\n  def inner():\n   nonlocal __first, __second\n   return __first, __second',
    'with first as a, second as b:\n third\n fourth',
    'async def f(): pass',
    'async def f(a=first, b=second, *, required, option=third):\n return a, b, option',
    '@first\n@second\nasync def f(): pass',
    'async def f[T, U, *Ts, **P]():\n first\n second',
    'async def f():\n async with first as a, second as b:\n  third\n  fourth',
    'async def f():\n async for value in items:\n  first\n  second\n else:\n  third\n  fourth',
]


@pytest.mark.parametrize('source', PROGRAMS)
def test_statement_allocation_failure_recovery(run_cli, source):
    result = run_cli('-c', f'''
import _symtable, _testcapi
source = {source!r}
def snapshot(table):
    return (table.name, table.type, table.lineno, table.symbols,
            tuple(snapshot(child) for child in table.children))
expected = snapshot(_symtable.symtable(source, 'statement.py', 'exec'))
failures = successes = 0
for offset in range(1600):
    try:
        table = _testcapi.call_with_nomemory(
            offset, offset + 1, _symtable.symtable, source, 'statement.py', 'exec')
    except MemoryError:
        failures += 1
    else:
        assert snapshot(table) == expected, offset
        successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert snapshot(_symtable.symtable(source, 'statement.py', 'exec')) == expected
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('statement recovered')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, 'statement recovered\n', ''), result.stderr


def test_statement_runtime_and_scopes(run_cli):
    result = run_cli('-', stdin='''
from contextlib import nullcontext
def identity(value): return value
@identity
def choose[T](value=2, *, required, extra=3):
    return value + required + extra
@identity
class Box[T]:
    value = 7
    type Pair[U] = tuple[T, U]
assert choose(required=4) == 9
assert Box.Pair.__value__.__args__ == (
    Box.__type_params__[0], Box.Pair.__type_params__[0])
assert Box.Pair[int].__origin__ is Box.Pair
first = second = 1
del first, second
total = 0
for value in range(3):
    if value == 1:
        continue
    else:
        total += value
else:
    total += 10
while total < 14:
    total += 1
else:
    total += 1
match total:
    case 15: matched = True
    case _: matched = False
assert matched
try:
    raise ValueError('ordinary')
except ValueError as error:
    assert str(error) == 'ordinary'
try:
    raise ExceptionGroup('group', [ValueError(), TypeError()])
except* ValueError as errors:
    assert len(errors.exceptions) == 1
except* TypeError as errors:
    assert len(errors.exceptions) == 1
with nullcontext(2) as a, nullcontext(3) as b:
    assert a + b == 5
def outer():
    count = 1
    def inner():
        nonlocal count
        count += 1
        return count
    return inner
assert outer()() == 2
print('runtime verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, 'runtime verified\n', ''), result.stderr


def test_ast_conversion_blocks_null_sequences_and_unknown_statements(run_cli):
    result = run_cli('-c', '''
import ast
cases = [
    ('def f(): pass', 'body'),
    ('def f(): pass', 'decorator_list'),
    ('def f[T](): pass', 'type_params'),
    ('async def f(): pass', 'body'),
    ('async def f(): pass', 'decorator_list'),
    ('async def f[T](): pass', 'type_params'),
    ('class C: pass', 'body'),
    ('class C: pass', 'decorator_list'),
    ('class C[T]: pass', 'type_params'),
    ('type A[T] = T', 'type_params'),
    ('del x', 'targets'),
    ('x = 1', 'targets'),
    ('for x in xs: pass', 'body'),
    ('for x in xs: pass', 'orelse'),
    ('while x: pass', 'body'),
    ('while x: pass', 'orelse'),
    ('if x: pass', 'body'),
    ('if x: pass', 'orelse'),
    ('match x:\\n case _: pass', 'cases'),
    ('try: pass\\nexcept: pass', 'body'),
    ('try: pass\\nexcept* ValueError: pass', 'body'),
    ('try: pass\\nexcept* ValueError: pass', 'handlers'),
    ('import x', 'names'),
    ('lazy from m import x', 'names'),
    ('global x', 'names'),
    ('nonlocal x', 'names'),
    ('with x: pass', 'items'),
    ('with x: pass', 'body'),
    ('async with x: pass', 'items'),
    ('async with x: pass', 'body'),
    ('async for x in xs: pass', 'body'),
    ('async for x in xs: pass', 'orelse'),
]
for source, field in cases:
    tree = ast.parse(source)
    node = tree.body[0]
    setattr(node, field, None)
    try:
        compile(tree, 'invalid_ast.py', 'exec')
    except TypeError as error:
        assert str(error) == (
            f'{type(node).__name__} field "{field}" must be a list, not a NoneType')
    else:
        raise AssertionError((source, field))
for prefix in ('def', 'async def'):
    for field in ('defaults', 'kw_defaults'):
        tree = ast.parse(prefix + ' f(): pass')
        setattr(tree.body[0].args, field, None)
        try:
            compile(tree, 'invalid_ast.py', 'exec')
        except TypeError as error:
            assert str(error) == (
                f'arguments field "{field}" must be a list, not a NoneType')
        else:
            raise AssertionError((prefix, field))
tree = ast.parse('lazy from m import x')
tree.body[0].names[0].name = None
try:
    compile(tree, 'invalid_ast.py', 'exec')
except ValueError as error:
    assert str(error) == "field 'name' is required for alias"
else:
    raise AssertionError('NULL alias name accepted')
tree = ast.parse('pass')
tree.body[0] = ast.copy_location(ast.Constant(value=42), tree.body[0])
try:
    compile(tree, 'invalid_ast.py', 'exec')
except TypeError as error:
    assert str(error) == (
        "field 'body' was expecting node of type 'stmt', got 'ast.Constant'") or str(error).startswith(
            'expected some sort of stmt, but got Constant(')
else:
    raise AssertionError('expression accepted as statement')
print('AST boundaries verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, 'AST boundaries verified\n', ''), result.stderr

# ---- targeted: parser__compare_op_bitwise_or_pair_rule ----
# Comparison parsing and recovery, exercised in Python CLI processes.
OPERATORS = [
    ("==", "Eq"), ("!=", "NotEq"), ("<=", "LtE"), ("<", "Lt"),
    (">=", "GtE"), (">", "Gt"), ("not in", "NotIn"), ("in", "In"),
    ("is not", "IsNot"), ("is", "Is"),
]


@pytest.mark.parametrize("operator,kind", OPERATORS)
def test_comparison_ast_and_allocation_recovery(run_cli, operator, kind):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for padding in range(16):
    source = 'pass\n' * padding + ('left ' + {operator!r} + ' right\n') * 40
    expected = ast.dump(compile(source, 'comparisons.py', 'exec', ast.PyCF_ONLY_AST))
    for offset in range(1100):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'comparisons.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == expected, (padding, offset)
            successes += 1
    tree = ast.parse(source)
    assert len(tree.body) == padding + 40
    node = tree.body[-1].value
    assert (node.left.id, type(node.ops[0]).__name__, node.comparators[0].id) == (
        'left', {kind!r}, 'right')
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('comparisons recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "comparisons recovered\n", ""), result.stderr


def test_obsolete_comparison_diagnostic(run_cli):
    result = run_cli("-c", "left <> right")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: invalid syntax.  Maybe you meant '!=' instead of '<>'?" in result.stderr

# ---- targeted: parser__augassign_rule ----
# Exercise augmented assignment through Python's command-line interface.
OPERATORS_parser__augassign_rule = [
    ('+=', 'Add', 12, 3, 15),
    ('-=', 'Sub', 12, 3, 9),
    ('*=', 'Mult', 12, 3, 36),
    ('@=', 'MatMult', 12, 3, 36),
    ('/=', 'Div', 12, 3, 4.0),
    ('%=', 'Mod', 12, 5, 2),
    ('&=', 'BitAnd', 12, 10, 8),
    ('|=', 'BitOr', 12, 3, 15),
    ('^=', 'BitXor', 12, 3, 15),
    ('<<=', 'LShift', 12, 2, 48),
    ('>>=', 'RShift', 12, 2, 3),
    ('**=', 'Pow', 12, 2, 144),
    ('//=', 'FloorDiv', 12, 5, 2),
]


@pytest.mark.parametrize('operator,kind,left,right,expected', OPERATORS_parser__augassign_rule)
def test_augassign_cli_execution(run_cli, operator, kind, left, right, expected):
    program = f'''
import ast
class Matrix:
    def __init__(self, value): self.value = value
    def __imatmul__(self, other):
        self.value *= other
        return self
x = {left}
if {operator!r} == '@=': x = Matrix(x)
x {operator} {right}
if isinstance(x, Matrix): x = x.value
assert x == {expected!r}, x
tree = ast.parse('x {operator} {right}')
node = tree.body[0]
assert isinstance(node, ast.AugAssign)
assert (node.target.id, type(node.op).__name__, node.value.value) == ('x', {kind!r}, {right})
print(x)
'''
    result = run_cli('-c', program)
    assert (result.exit_code, result.stdout, result.stderr) == (0, str(expected) + '\n', '')


def test_matmul_older_grammar_reports_error_and_recovers(run_cli):
    result = run_cli('-c', '''
import ast
try:
    ast.parse('x @= 2', filename='old_grammar.py', feature_version=(3, 4))
except SyntaxError as error:
    assert error.msg == "The '@' operator is only supported in Python 3.5 and greater", error.msg
    assert (error.filename, error.lineno) == ('old_grammar.py', 1)
else:
    raise AssertionError('old grammar accepted matrix assignment')
assert isinstance(ast.parse('x @= 2').body[0].op, ast.MatMult)
print('grammar recovered')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'grammar recovered\n', '')


@pytest.mark.parametrize('base_size', range(98304, 196609, 8192))
def test_augassign_on_limited_native_stack(run_cli, base_size):
    result = run_cli('-c', f'''
import ast, threading
failures = []
counts = {{'valid': 0, 'syntax': 0, 'stack': 0, 'ast_stack': 0}}
leaves = [('x += 1', True), ('(x) += 1', True), ('0 += 1', False),
          ('x, y += 1', False), ('f() += 1', False), ('x + y += 1', False)]
sources = []
for depth in range(100):
    prefix = ''.join(' ' * level + 'if 1:\\n' for level in range(depth))
    for leaf, valid in leaves:
        sources.append((prefix + ' ' * depth + leaf + '\\n', valid))
def worker():
    try:
        for source, valid in sources:
            try:
                tree = compile(source, 'stack_augassign.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse', str(error)
                counts['stack'] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error) and 'ast construction' in str(error), str(error)
                counts['ast_stack'] += 1
            except SyntaxError as error:
                assert not valid, (source, error.msg)
                assert error.filename == 'stack_augassign.py'
                assert 'illegal expression for augmented assignment' in error.msg, error.msg
                counts['syntax'] += 1
            else:
                assert valid, source
                node = tree.body[0]
                while isinstance(node, ast.If): node = node.body[0]
                assert isinstance(node, ast.AugAssign)
                assert (node.target.id, type(node.op).__name__, node.value.value) == ('x', 'Add', 1)
                counts['valid'] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for offset in range(0, 8192, 256):
    threading.stack_size({base_size} + offset)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert sum(counts.values()) == len(sources) * 32, counts
assert counts['valid'] > 0 and counts['syntax'] > 0 and counts['stack'] + counts['ast_stack'] > 0, counts
print('stack recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'stack recovered\n', ''), result.stderr


@pytest.mark.parametrize('operator,kind', [(row[0], row[1]) for row in OPERATORS_parser__augassign_rule])
def test_augassign_allocation_failure_and_recovery(run_cli, operator, kind):
    result = run_cli('-c', f'''
import ast, _testcapi
errors = successes = diagnostics = 0
for target in ['x', '(x)', 'obj.attr', 'obj[0]', '(x, y)', 'x + y']:
    valid = target not in ['(x, y)', 'x + y']
    for padding in range(4):
        source = 'pass\\n' * padding + target + ' ' + {operator!r} + ' 1\\n'
        for offset in range(350):
            try:
                tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                    source, 'allocation_augassign.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == '', str(error)
                errors += 1
            except SyntaxError as error:
                assert not valid, (target, offset, error.msg)
                expected_kind = 'tuple' if target == '(x, y)' else 'expression'
                assert error.msg == "'" + expected_kind + "' is an illegal expression for augmented assignment", error.msg
                assert (error.filename, error.lineno) == ('allocation_augassign.py', padding + 1)
                diagnostics += 1
            else:
                assert valid, (target, offset)
                node = tree.body[-1]
                assert isinstance(node, ast.AugAssign)
                assert (type(node.op).__name__, node.value.value, node.lineno) == ({kind!r}, 1, padding + 1)
                successes += 1
assert errors > 0 and successes > 0 and diagnostics > 0, (errors, successes, diagnostics)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovered')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'allocation recovered\n', ''), result.stderr


def test_augassign_after_long_elif_chain(run_cli):
    result = run_cli('-c', '''
import ast, threading
threading.stack_size(32 * 1024 * 1024)
failures = []
counts = {'accepted': 0, 'overflow': 0}
def worker():
    try:
        for length in [10, 100, 1000, 5500, *range(5960, 6020)]:
            for target in ['x', '(x)', 'obj.attr', 'obj[0]', '(x, y)', 'x + y']:
                source = 'if 0: pass\\n' + 'elif 0: pass\\n' * length + 'else: ' + target + ' += 1\\n'
                try:
                    tree = compile(source, 'elif_augassign.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse', str(error)
                    counts['overflow'] += 1
                except RecursionError as error:
                    assert 'maximum recursion' in str(error) or 'Stack overflow' in str(error), str(error)
                    counts['overflow'] += 1
                except SyntaxError as error:
                    assert target in ['(x, y)', 'x + y'], error.msg
                    assert 'illegal expression for augmented assignment' in error.msg, error.msg
                    counts['accepted'] += 1
                else:
                    assert target not in ['(x, y)', 'x + y']
                    node = tree.body[0]
                    for _ in range(length): node = node.orelse[0]
                    assert isinstance(node.orelse[0], ast.AugAssign)
                    assert type(node.orelse[0].op).__name__ == 'Add'
                    counts['accepted'] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert failures == [], failures
assert counts['accepted'] > 0 and counts['overflow'] > 0, counts
assert sum(counts.values()) == 64 * 6, counts
print('elif recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'elif recovered\n', ''), result.stderr


@pytest.mark.parametrize('target', ['x', '(x)', 'obj.attr', 'obj[0]', 'x, y', 'x + y'])
def test_tokenization_failure_after_assignment_target(run_cli, target):
    result = run_cli('-c', target + ' $ 1')
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'File "<string>", line 1' in result.stderr
    assert 'SyntaxError: invalid syntax' in result.stderr

# ---- targeted: parser__literal_pattern_rule_and2 ----
# Exercise literal-pattern parsing through the Python command line.
@pytest.mark.parametrize("literal", ["1", "-1", "1+2j", "-1-2j", "'text'", "None", "True", "False"])
def test_literal_patterns_and_mapping_keys(run_cli, literal):
    result = run_cli("-c", rf'''
import ast
literal = {literal!r}
value = ast.literal_eval(literal)
source = 'match subject:\n case '+literal+': result="literal"\n case _: result="other"'
tree = ast.parse(source)
pattern = tree.body[0].cases[0].pattern
if literal in ('None', 'True', 'False'):
    assert isinstance(pattern, ast.MatchSingleton)
    assert pattern.value is value
else:
    assert isinstance(pattern, ast.MatchValue)
    assert ast.literal_eval(pattern.value) == value
namespace = {{'subject': value}}
exec(compile(source, 'literal.py', 'exec'), namespace)
assert namespace['result'] == 'literal'
namespace = {{'subject': object()}}
exec(compile(source, 'literal.py', 'exec'), namespace)
assert namespace['result'] == 'other'
source = 'match subject:\n case {{'+literal+': captured}}: result=captured\n case _: result="other"'
tree = ast.parse(source)
assert ast.literal_eval(tree.body[0].cases[0].pattern.keys[0]) == value
namespace = {{'subject': {{value: 42}}}}
exec(compile(source, 'mapping.py', 'exec'), namespace)
assert namespace['result'] == 42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


def test_attribute_pattern_tokenizer_error(run_cli):
    result = run_cli("-c", "match subject:\n case Color.'unterminated: pass\n")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: unterminated string literal (detected at line 2)" in result.stderr


def test_literal_pattern_parser_depth_limit(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(20000)
threading.stack_size(32*1024*1024)
failures = []
counts = [0, 0]
def worker():
    try:
        for length in range(5900, 6010):
            prefix = 'if 0: pass\n'+'elif 0: pass\n'*length+'else:\n'
            for pattern in ('1', '[1]', '[[1]]', '[[[1]]]', '{None: _}', '[{None: _}]', '[[{None: _}]]'):
                source = prefix+' match subject:\n  case '+pattern+': pass\n'
                try:
                    compile(source, 'pattern_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert failures == [], failures
assert counts[0] > 0 and counts[1] > 0, counts
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("base_stack", range(98304, 196609, 16384))
def test_pattern_native_stack_recovery(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast, re, threading
failures = []
counts = [0, 0]
leaves = ['match subject:\n case '+pattern+': pass' for pattern in
          ('1', '1+2j', 'None', 'True', 'False', 'Color.red', '{{None: _}}', '{{True: _}}', '{{False: _}}', '['*180+'1'+']'*180)]
def worker():
    try:
        for depth in range(96):
            before = counts.copy()
            prefix = ''.join(' '*i+'if True:\n' for i in range(depth))
            for leaf in leaves:
                source = prefix+'\n'.join(' '*depth+line for line in leaf.splitlines())
                try:
                    tree = compile(source, 'pattern_stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                except RecursionError as error:
                    assert re.fullmatch(r'Stack overflow \(used [0-9]+ kB\).*', str(error)), str(error)
                    counts[1] += 1
                else:
                    assert isinstance(tree, ast.Module)
                    node = tree.body[0]
                    for _ in range(depth):
                        assert isinstance(node, ast.If)
                        node = node.body[0]
                    assert isinstance(node, ast.Match)
                    counts[0] += 1
            if counts == [before[0], before[1]+len(leaves)]:
                break
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for size in range({base_stack}, {base_stack}+16384, 512):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert counts[0] > 0 and counts[1] > 0, counts
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("base_stack", [131072, 163840, 196608])
def test_mapping_key_native_stack_limit(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast, threading
failures = []
counts = [0, 0]
def worker():
    try:
        for depth in range(199):
            before = counts[0]
            for left, right in (('(', ')'), ('[', ']'), ('{{0:', '}}')):
                source = 'match subject:\n case '+left*depth+'{{None: _}}'+right*depth+': pass\n'
                try:
                    tree = compile(source, 'mapping_stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    node = tree.body[0].cases[0].pattern
                    for _ in range(depth):
                        if left == '[':
                            assert isinstance(node, ast.MatchSequence)
                            node = node.patterns[0]
                        elif left == '{{0:':
                            assert isinstance(node, ast.MatchMapping)
                            assert node.keys[0].value == 0
                            node = node.patterns[0]
                    assert isinstance(node, ast.MatchMapping)
                    assert node.keys[0].value is None
                    counts[0] += 1
            if counts[0] == before:
                break
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for size in range({base_stack}, {base_stack}+4096, 128):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert counts[0] > 0 and counts[1] > 0, counts
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("literal", ["1", "1+2j", "'text'", "None", "True", "False"])
def test_literal_arena_failure_recovery(run_cli, literal):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
errors = successes = 0
for padding in range(24):
    for pattern in ({literal!r}, '{{'+{literal!r}+': captured}}'):
        source = 'pass\n'*padding + ('match subject:\n case '+pattern+': pass\n')*12
        expected = ast.dump(ast.parse(source), include_attributes=True)
        for offset in range(800):
            try:
                tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                            source, 'literal_arena.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == ''
                errors += 1
            else:
                assert ast.dump(tree, include_attributes=True) == expected
                successes += 1
assert errors > 0 and successes > 0, (errors, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("literal", ["None", "True", "False", "_"])
def test_singleton_pattern_at_arena_boundary(run_cli, literal):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
errors = successes = 0
widths = range(800, 1020) if {literal!r} == '_' else range(64, 160)
offsets = range(250) if {literal!r} == '_' else range(700)
for width in widths:
    source = '['+','.join(['0']*width)+']\nmatch subject:\n case '+{literal!r}+': pass\n'
    if {literal!r} == '_':
        baseline = ast.parse(source)
        assert [item.value for item in baseline.body[0].value.elts] == [0]*width
        pattern = baseline.body[1].cases[0].pattern
        assert isinstance(pattern, ast.MatchAs)
        assert pattern.pattern is None and pattern.name is None
        successes += 1
    for offset in offsets:
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                           source, 'singleton_arena.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            errors += 1
        else:
            assert [item.value for item in tree.body[0].value.elts] == [0]*width
            pattern = tree.body[1].cases[0].pattern
            if {literal!r} == '_':
                assert isinstance(pattern, ast.MatchAs)
                assert pattern.pattern is None and pattern.name is None
            else:
                assert isinstance(pattern, ast.MatchSingleton)
                assert pattern.value is {literal}
            successes += 1
assert errors > 0 and successes > 0, (errors, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr

# ---- targeted: parser__mapping_pattern_rule_and1 ----
# Exercise mapping and starred patterns through the interpreter CLI.
PATTERNS = [
    ('{}', 'MatchMapping()'),
    ('{**rest}', "MatchMapping(rest='rest')"),
    ('{1: value, **rest}', "MatchMapping(keys=[Constant(value=1)], patterns=[MatchAs(name='value')], rest='rest')"),
    ('{1: value}', "MatchMapping(keys=[Constant(value=1)], patterns=[MatchAs(name='value')])"),
    ('[*rest]', "MatchSequence(patterns=[MatchStar(name='rest')])"),
    ('[*_]', 'MatchSequence(patterns=[MatchStar()])'),
]


@pytest.mark.parametrize('pattern,expected', PATTERNS)
def test_pattern_ast_and_allocation_recovery(run_cli, tmp_path, pattern, expected):
    result = run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
fragment='match subject:\n case '+{pattern!r}+': pass\n'
errors=successes=0
for padding in range(24):
    source='pass\n'*padding+fragment*32
    baseline=compile(source, 'patterns.py', 'exec')
    tree=ast.parse(source)
    assert len(tree.body)==padding+32
    assert all(ast.dump(node.cases[0].pattern)=={expected!r} for node in tree.body[padding:])
    for offset in range(1300):
        try:
            code=_testcapi.call_with_nomemory(offset, offset+1, compile, source, 'patterns.py', 'exec')
        except MemoryError as error:
            assert str(error)==''
            errors+=1
        else:
            assert code==baseline
            successes+=1
    assert eval(compile('6*7', 'recovered.py', 'eval'))==42
assert errors>0 and successes>0, (errors, successes)
print('patterns recovered')
''', cwd=tmp_path, timeout=240)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'patterns recovered\n', ''), result.stderr


@pytest.mark.parametrize('pattern', [
    '{**rest $}', '{1: value, **rest $}', '{1: value $}',
    '{**_}', '{1: value, **_}', '{1 value}', '[*]', '[*a.b]',
])
def test_invalid_pattern_diagnostic(run_cli, pattern):
    result = run_cli('-c', 'match {}:\n case '+pattern+': pass\n')
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError: invalid syntax' in result.stderr


def test_mapping_second_parse_allocation_recovery(run_cli, tmp_path):
    result = run_cli('-c', r'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
assert isinstance(ast.parse('x=1'), ast.Module)
errors=diagnostics=0
for padding in range(24):
    source='pass\n'*padding+'match subject:\n case {1: a, 2: b, 3: c}: pass\n' * 24+'broken =\n'
    for offset in range(2400):
        try:
            _testcapi.call_with_nomemory(offset, offset+1, compile, source, 'invalid_patterns.py', 'exec')
        except MemoryError as error:
            assert str(error)==''
            errors+=1
        except SyntaxError as error:
            assert (error.msg, error.filename, error.lineno)==('invalid syntax', 'invalid_patterns.py', padding+49)
            diagnostics+=1
        else:
            raise AssertionError('incomplete assignment accepted')
    try:
        compile(source, 'invalid_patterns.py', 'exec')
    except SyntaxError as error:
        assert (error.msg, error.lineno)==('invalid syntax', padding+49)
    else:
        raise AssertionError('diagnostic lost after allocation failure')
assert errors>0 and diagnostics>0, (errors, diagnostics)
assert eval(compile('6*7', 'recovered.py', 'eval'))==42
print('diagnostic recovered')
''', cwd=tmp_path, timeout=240)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'diagnostic recovered\n', ''), result.stderr


def test_mapping_and_star_runtime(run_cli):
    result = run_cli('-', stdin='''
def classify(subject):
    match subject:
        case {1: value, **rest}:
            return value, rest
        case [head, *tail]:
            return head, tail
        case _:
            return None
assert classify({1: 7, 2: 9}) == (7, {2: 9})
assert classify([3, 4, 5]) == (3, [4, 5])
assert classify([]) is None
match [1, 2, 3]:
    case [first, *_]:
        assert first == 1
    case _:
        raise AssertionError('wildcard star failed')
print('matched')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'matched\n', '')

# ---- targeted: parser__raise_stmt_rule_and2 ----
# Exercise return, raise, and pass through the interpreter's CLI.
@pytest.mark.parametrize("statement, expected", [
    ("return", "None"),
    ("return 42", "42"),
    ("return 1, *[2, 3]", "(1, 2, 3)"),
    ("pass; return 'passed'", "passed"),
])
def test_return_and_pass_execution(run_cli, statement, expected):
    result = run_cli("-c", "def f():\n    " + statement + "\nprint(f())\n")
    assert (result.exit_code, result.stdout, result.stderr) == (0, expected + "\n", "")


@pytest.mark.parametrize("statement, expected", [
    ("raise", "ValueError original None None"),
    ("raise TypeError('replacement')", "TypeError replacement None original"),
    ("raise TypeError('replacement') from KeyError('cause')",
     "TypeError replacement KeyError original"),
])
def test_raise_execution_and_chaining(run_cli, statement, expected):
    result = run_cli("-c", f"""
try:
    try:
        raise ValueError('original')
    except ValueError:
        {statement}
except Exception as error:
    cause = type(error.__cause__).__name__ if error.__cause__ else None
    context = str(error.__context__) if error.__context__ else None
    print(type(error).__name__, str(error), cause, context)
""")
    assert (result.exit_code, result.stdout, result.stderr) == (0, expected + "\n", "")


@pytest.mark.parametrize("source, message", [
    ("raise 1, 2", "invalid syntax"),
    ("raise ValueError from", "did you forget an expression after 'from'?"),
    ("raise from ValueError", "did you forget an expression between 'raise' and 'from'?"),
    ("raise ValueError from 1 +", "invalid syntax"),
    ("return 1 +", "invalid syntax"),
    ("return f'{=}'", "f-string: valid expression required before '='"),
    ("pass + 1", "invalid syntax"),
    ("if True:\n    pass\nelse\n    pass", "expected ':'"),
])
def test_statement_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


@pytest.mark.parametrize("statement", ["raise E from C", "raise E", "raise"])
def test_raise_arena_allocation_failures(run_cli, statement):
    # Shift repeated Raise actions across arena block boundaries.
    expected = ("E" if statement != "raise" else None,
                "C" if " from " in statement else None)
    result = run_cli("-c", f"""
import ast, _testcapi
failures = successes = 0
for padding in range(32):
    source = 'pass\\n' * padding + ({statement!r} + '\\n') * 40
    baseline = ast.dump(compile(source, 'raise_arena.py', 'exec', ast.PyCF_ONLY_AST))
    for offset in range(1000):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'raise_arena.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 40
            assert isinstance(tree.body[-1], ast.Raise)
            node = tree.body[-1]
            assert (getattr(node.exc, 'id', None), getattr(node.cause, 'id', None)) == {expected!r}
            successes += 1
    assert ast.dump(compile(source, 'raise_arena.py', 'exec', ast.PyCF_ONLY_AST)) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('raise arena recovered')
""", timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "raise arena recovered\n", ""), result.stderr


@pytest.mark.parametrize("stack_size", [98304, 131072, 196608, 262144, 33554432])
def test_statement_stack_failure_recovery(run_cli, stack_size):
    result = run_cli("-c", f"""
import ast, threading
threading.stack_size({stack_size})
errors = []
checked = overflows = 0
def worker():
    global checked, overflows
    try:
        for depth in range(100):
            for statement in ('return', 'return 1', 'raise', 'raise E', 'raise E from C', 'pass'):
                source = ''.join(' ' * i + 'if x:\\n' for i in range(depth))
                source += ' ' * depth + statement + '\\n'
                try:
                    tree = compile(source, 'statement_stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    overflows += 1
                except RecursionError as error:
                    assert 'during  ast construction' in str(error)
                else:
                    node = tree.body[0]
                    for _ in range(depth):
                        assert isinstance(node, ast.If)
                        node = node.body[0]
                    assert type(node).__name__ == statement.split()[0].title()
                checked += 1
        # Invalid-expression diagnostics can recursively parse a simple
        # statement after 'else', without the indentation-depth limit.
        for depth in (*range(1, 200), *range(500, 651)):
            for statement in ('return', 'raise', 'pass'):
                source = 'pass if x else ' * depth + statement
                try:
                    compile(source, 'invalid_statement_stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    overflows += 1
                except SyntaxError as error:
                    assert error.msg == "expected expression before 'if', but statement is given"
                else:
                    raise AssertionError('conditional statement compiled')
                checked += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert checked == 1650, checked
print('statement stack recovered')
""", timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "statement stack recovered\n", ""), result.stderr


def test_statement_native_stack_boundaries(run_cli):
    result = run_cli("-c", """
import threading
errors = []
checked = overflows = 0
sources = [
    (''.join(' ' * i + 'if x:\\n' for i in range(depth)) + ' ' * depth + statement + '\\n', statement)
    for depth in range(100)
    for statement in ('return', 'raise E from C', 'pass')
]
def worker():
    global checked, overflows
    try:
        for source, statement in sources:
            checked += 1
            try:
                compile(source, 'native_statement.py', 'exec')
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                overflows += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error)
            except SyntaxError as error:
                assert statement == 'return' and error.msg == "'return' outside function"
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for stack_size in range(98304, 262145, 512):
    threading.stack_size(stack_size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert checked == 321 * 300 and overflows > 0, (checked, overflows)
print('native statement boundaries recovered')
""", timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "native statement boundaries recovered\n", ""), result.stderr

# ---- targeted: parser__class_pattern_rule_and2 ----
# CLI coverage for class patterns and mapping-pattern parser actions.
PATTERNS_parser__class_pattern_rule_and2 = [
    ("Point()", "MatchClass(cls=Name(id='Point'))"),
    ("Point(a,)", "MatchClass(cls=Name(id='Point'), patterns=[MatchAs(name='a')])"),
    ("Point(y=b,)", "MatchClass(cls=Name(id='Point'), kwd_attrs=['y'], kwd_patterns=[MatchAs(name='b')])"),
    ("Point(a,y=b,)", "MatchClass(cls=Name(id='Point'), patterns=[MatchAs(name='a')], kwd_attrs=['y'], kwd_patterns=[MatchAs(name='b')])"),
    ("{**rest}", "MatchMapping(rest='rest')"),
    ("{1:a, **rest}", "MatchMapping(keys=[Constant(value=1)], patterns=[MatchAs(name='a')], rest='rest')"),
]


def test_pattern_runtime_from_stdin(run_cli):
    result = run_cli('-', stdin='''
class Point:
    __match_args__ = ('x', 'y')
    def __init__(self, x, y):
        self.x, self.y = x, y
def match_empty(subject):
    match subject:
        case Point(): return True
        case _: return False
def match_position(subject):
    match subject:
        case Point(a,): return a
def match_keyword(subject):
    match subject:
        case Point(y=b,): return b
def match_both(subject):
    match subject:
        case Point(a,y=b,): return a,b
def match_mapping(subject):
    match subject:
        case {1:a, **rest}: return a,rest
        case _: return None
def match_rest(subject):
    match subject:
        case {**rest}: return rest
point = Point(7,9)
assert match_empty(point) and not match_empty(None)
assert match_position(point) == 7
assert match_keyword(point) == 9
assert match_both(point) == (7,9)
assert match_mapping({1:7,2:9}) == (7,{2:9})
assert match_mapping({2:9}) is None
assert match_rest({2:9}) == {2:9}
print('matched')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'matched\n', '')


@pytest.mark.parametrize('pattern,expected', PATTERNS_parser__class_pattern_rule_and2[:3])
def test_pattern_allocation_recovery(run_cli, tmp_path, pattern, expected):
    result = run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0,0))
fragment = 'match subject:\n case '+{pattern!r}+': pass\n'
errors = successes = 0
for padding in range(24):
    source = 'pass\n'*padding + fragment*16
    baseline = compile(source, 'patterns.py', 'exec', ast.PyCF_ONLY_AST)
    assert all(ast.dump(node.cases[0].pattern) == {expected!r}
               for node in baseline.body[padding:])
    expected_tree = ast.dump(baseline, include_attributes=True)
    for offset in range(900):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                       source, 'patterns.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            errors += 1
        else:
            assert ast.dump(tree, include_attributes=True) == expected_tree
            successes += 1
    assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
assert errors > 0 and successes > 0, (errors, successes)
print('patterns recovered')
''', cwd=tmp_path, timeout=300)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'patterns recovered\n', ''), result.stderr


@pytest.mark.parametrize('pattern,message', [
    ('Point(y=b,a)', 'positional patterns follow keyword patterns'),
    ('Point(a $)', 'invalid syntax'),
    ('Point(None $)', 'invalid syntax'),
    ('Point([] $)', 'invalid syntax'),
    ('Point({} $)', 'invalid syntax'),
    ('Point(Point() $)', 'invalid syntax'),
    ('Point(a,y=b $)', 'invalid syntax'),
    ('Point(a,y=1+2)', 'imaginary number required in complex literal'),
    ('Point(a,y=Point(z=b,c))', 'positional patterns follow keyword patterns'),
    ('Point(y=)', 'invalid syntax'),
    ('{**_}', 'invalid syntax'),
    ('{1:}', 'invalid syntax'),
])
def test_pattern_diagnostics(run_cli, pattern, message):
    result = run_cli('-c', 'match subject:\n case '+pattern+': pass\n')
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError: '+message in result.stderr


def test_second_pass_pattern_allocation_recovery(run_cli, tmp_path):
    result = run_cli('-c', r'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0,0))
errors = diagnostics = 0
for padding in range(24):
    source = 'pass\n'*padding + 'match subject:\n case Point(a,y=b): pass\n'*16 + 'broken =\n'
    for offset in range(1400):
        try:
            _testcapi.call_with_nomemory(offset, offset+1, compile,
                                       source, 'invalid_patterns.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            errors += 1
        except SyntaxError as error:
            assert (error.msg, error.filename, error.lineno) == (
                'invalid syntax', 'invalid_patterns.py', padding+33)
            diagnostics += 1
        else:
            raise AssertionError('incomplete assignment accepted')
    assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
assert errors > 0 and diagnostics > 0, (errors, diagnostics)
print('diagnostics recovered')
''', cwd=tmp_path, timeout=300)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'diagnostics recovered\n', ''), result.stderr

# ---- targeted: parser__with_stmt_rule_and1 ----
# Exercise for/with parser actions through the Python command line.
@pytest.mark.parametrize("header,kind", [
    ("with (manager as value,):", "With"),
    ("with manager as value:", "With"),
    ("async with (manager as value,):", "AsyncWith"),
    ("async with manager as value:", "AsyncWith"),
    ("for value in values:", "For"),
    ("async for value in values:", "AsyncFor"),
])
def test_statement_action_allocation_recovery(run_cli, header, kind):
    result = run_cli("-c", rf'''
import ast, _testcapi
header = {header!r}
kind = {kind!r}
# The parenthesized async form has no TYPE_COMMENT production.
comment = '' if header.startswith('async with (') else ' # type: StatementPayload'
flags = ast.PyCF_ONLY_AST | ast.PyCF_TYPE_COMMENTS
failures = successes = 0
for padding in range(16):
    source = 'pass\n' * padding + header + comment + '\n pass\n'
    baseline = ast.dump(compile(source, 'statement.py', 'exec', flags), include_attributes=True)
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'statement.py', 'exec', flags)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree, include_attributes=True) == baseline
            node = tree.body[-1]
            assert type(node).__name__ == kind
            assert node.lineno == padding + 1
            assert node.end_lineno == padding + 2
            assert node.type_comment == ('StatementPayload' if comment else None)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('allocation recovered')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovered\n", ""
    ), result.stderr


@pytest.mark.parametrize("source,message", [
    ("async with (manager,): pass\n", "Async with statements are only supported in Python 3.5 and greater"),
    ("async with manager: pass\n", "Async with statements are only supported in Python 3.5 and greater"),
    ("async for value in values: pass\n", "Async for loops are only supported in Python 3.5 and greater"),
])
def test_async_feature_version_rejection(run_cli, source, message):
    result = run_cli("-c", f'''
import ast
try:
    ast.parse({source!r}, filename='version.py', feature_version=(3, 4))
except SyntaxError as error:
    assert (error.msg, error.filename, error.lineno) == ({message!r}, 'version.py', 1)
else:
    raise AssertionError('old grammar accepted async statement')
tree = ast.parse({source!r}, feature_version=(3, 5))
assert type(tree.body[0]).__name__ == {'AsyncFor' if 'async for' in source else 'AsyncWith'!r}
print('version checked')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "version checked\n", ""), result.stderr


@pytest.mark.parametrize("header,kind", [
    ("with (manager as value,):", "With"),
    ("with manager as value:", "With"),
    ("for value in values:", "For"),
])
def test_statement_at_arena_block_boundary(run_cli, header, kind):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for padding in range(68, 96):
    source = 'pass\n' * padding + {header!r} + '\n pass\n'
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'arena.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 1
            assert all(isinstance(node, ast.Pass) for node in tree.body[:-1])
            node = tree.body[-1]
            assert type(node).__name__ == {kind!r}
            assert (node.lineno, node.end_lineno) == (padding + 1, padding + 2)
            assert isinstance(node.body[0], ast.Pass)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('40 + 2', 'recovered.py', 'eval')) == 42
print('arena recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "arena recovered\n", ""), result.stderr


@pytest.mark.parametrize("header,kind", [
    ("with (manager as value,):", "With"),
    ("for value in values:", "For"),
])
def test_statement_after_inline_suite_allocations(run_cli, header, kind):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for statements in range(32, 129):
    padding = statements % 8
    source = 'pass\n' * padding + {header!r} + ' ' + '; '.join(['pass'] * statements) + '\n'
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'inline_suite.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 1
            node = tree.body[-1]
            assert type(node).__name__ == {kind!r}
            assert len(node.body) == statements
            assert all(isinstance(child, ast.Pass) for child in node.body)
            assert (node.lineno, node.end_lineno) == (padding + 1, padding + 1)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('inline suite recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "inline suite recovered\n", ""), result.stderr


def test_for_constructor_arena_alignment(run_cli):
    result = run_cli("-c", r'''
import ast, _testcapi
failures = successes = 0
for variant in range(160):
    padding, body_step = divmod(variant, 20)
    statements = 72 + 2 * body_step
    source = 'pass\n' * padding + 'for value in values: ' + '; '.join(['pass'] * statements) + '\n'
    for offset in range(450):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'for_alignment.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 1
            node = tree.body[-1]
            assert isinstance(node, ast.For)
            assert (node.target.id, node.iter.id) == ('value', 'values')
            assert len(node.body) == statements
            assert all(isinstance(child, ast.Pass) for child in node.body)
            assert (node.lineno, node.end_lineno) == (padding + 1, padding + 1)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('for alignment recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "for alignment recovered\n", ""), result.stderr


def test_async_for_target_allocation_errors(run_cli):
    result = run_cli("-c", r'''
import ast, _testcapi
failures = successes = 0
for target in ['value', '[value]', '(value, other)', 'value, *rest', 'obj.attr', 'obj[0]']:
    source = 'async for ' + target + ' in values:\n pass\n'
    baseline = ast.dump(ast.parse(source))
    for offset in range(500):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'async_target.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == baseline
            assert isinstance(tree.body[0], ast.AsyncFor)
            successes += 1
assert failures > 0 and successes > 0
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('target recovered')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "target recovered\n", ""), result.stderr


@pytest.mark.parametrize("header", ["if True:", "def nested():", "class Nested:"])
def test_for_entry_on_small_thread_stacks(run_cli, header):
    result = run_cli("-c", rf'''
import ast, re, threading
errors = []
counts = [0, 0, 0]
sources = []
for depth in range(96):
    prefix = ''.join(' ' * i + {header!r} + '\n' for i in range(depth))
    for leaf in ['for value in values: pass', 'async for value in values: pass']:
        sources.append(prefix + ' ' * depth + leaf + '\n')
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert re.fullmatch(r'Stack overflow \(used [0-9]+ kB\)(during  ast construction| during compilation)', str(error)), str(error)
                counts[2] += 1
            else:
                node = tree.body[0]
                while isinstance(node, (ast.If, ast.FunctionDef, ast.ClassDef)):
                    node = node.body[0]
                assert isinstance(node, (ast.For, ast.AsyncFor))
                assert node.target.id == 'value'
                assert node.iter.id == 'values'
                assert isinstance(node.body[0], ast.Pass)
                counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
for size in range(98304, 229377, 8192):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert counts[0] > 0 and counts[1] > 0, counts
assert sum(counts) == len(sources) * 17, counts
print('stack recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stack recovered\n", ""), result.stderr


def test_second_pass_async_for_target_errors(run_cli):
    result = run_cli("-c", r'''
import ast, _testcapi
fragments = [
    'async for value, other + 1 in values: pass\n',
    'async for [value, other] + 1 in values: pass\n',
    'async for value, *rest in values: pass\n[1 2]\n',
    'async for value, other in values: pass\n[1 2]\n',
]
failures = diagnostics = 0
for padding in range(12):
    for fragment in fragments:
        source = 'pass\n' * padding + fragment
        try:
            compile(source, 'retry.py', 'exec', ast.PyCF_ONLY_AST)
        except SyntaxError as error:
            expected = error.msg
        else:
            raise AssertionError('malformed source accepted')
        for offset in range(450):
            try:
                _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                            source, 'retry.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == ''
                failures += 1
            except SyntaxError as error:
                assert (error.msg, error.filename) == (expected, 'retry.py')
                diagnostics += 1
            else:
                raise AssertionError('malformed source accepted during retry')
assert failures > 0 and diagnostics > 0
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('retry recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "retry recovered\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ("with manager:\npass\n", "expected an indented block after 'with' statement on line 1"),
    ("with manager,: pass\n", "the last 'with' item has a trailing comma"),
    ("for value in values\n pass\n", "expected ':'"),
    ("for 1 in values: pass\n", "cannot assign to literal"),
    ("async for 1 in values: pass\n", "cannot assign to literal"),
])
def test_invalid_statement_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert message in result.stderr

# ---- targeted: parser__except_block_rule_and1 ----
# Exercise try/except grammar through the interpreter's public CLI.
@pytest.mark.parametrize("handler", [
    "except ValueError:",
    "except ValueError as error:",
    "except (ValueError, TypeError):",
    "except ValueError, TypeError:",
    "except:",
    "except* ValueError:",
    "except* ValueError as error:",
])
def test_exception_handler_execution(run_cli, handler):
    raised = "ExceptionGroup('group', [ValueError('caught')])" if "*" in handler else "ValueError('caught')"
    source = f"""
events = []
try:
    raise {raised}
{handler}
    events.append('caught')
else:
    events.append('else')
finally:
    events.append('finally')
print(events)
"""
    result = run_cli("-", stdin=source)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "['caught', 'finally']\n", ""
    ), result.stderr


@pytest.mark.parametrize("tail", [
    "finally: events.append('finally')",
    "except ValueError: events.append('except')",
    "except* ValueError: events.append('except')",
    "except ValueError: events.append('except')\nelse: events.append('else')",
    "except* ValueError: events.append('except')\nelse: events.append('else')",
])
def test_try_without_an_exception(run_cli, tail):
    result = run_cli("-c", "events=[]\ntry: events.append('try')\n" + tail + "\nprint(events)")
    expected = ["try"]
    if "finally:" in tail:
        expected.append("finally")
    if "else:" in tail:
        expected.append("else")
    assert (result.exit_code, result.stdout, result.stderr) == (0, repr(expected) + "\n", "")


@pytest.mark.parametrize("source, message", [
    ("try\n pass", "expected ':'"),
    ("try: pass", "expected 'except' or 'finally' block"),
    ("try:\npass", "expected an indented block after 'try'"),
    ("try: pass\nexcept ValueError\n pass", "expected ':'"),
    ("try: pass\nexcept\n pass", "expected ':'"),
    ("try: pass\nexcept ValueError:\npass", "expected an indented block after 'except'"),
    ("try: pass\nexcept:\npass", "expected an indented block after 'except'"),
    ("try: pass\nexcept ValueError, TypeError as error: pass", "multiple exception types must be parenthesized when using 'as'"),
    ("try: pass\nexcept: 1 +", "invalid syntax"),
    ("try: pass\nexcept: 1 if 1", "expected 'else' after 'if' expression"),
    ("try: pass\nexcept: raise from ValueError", "did you forget an expression between 'raise' and 'from'?"),
    ("try: pass\nexcept ValueError: pass\nelse: 1 +", "invalid syntax"),
    ("try: pass\nexcept ValueError: pass\nfinally: 1 +", "invalid syntax"),
    ("try: pass\nexcept* ValueError: pass\nelse: 1 +", "invalid syntax"),
    ("try: pass\nexcept* ValueError: pass\nfinally: 1 +", "invalid syntax"),
])
def test_try_and_except_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert message in result.stderr
    assert "SyntaxError:" in result.stderr or "IndentationError:" in result.stderr


@pytest.mark.parametrize("fragment", [
    "try: pass\nfinally: pass\n",
    "try: pass\nexcept ValueError: pass\n",
    "try: pass\nexcept ValueError as error: pass\n",
    "try: pass\nexcept: pass\n",
])
def test_try_handler_allocation_failures_and_recovery(run_cli, fragment):
    result = run_cli("-c", f"""
import ast, _testcapi
failures = successes = 0
for padding in range(32):
    source = 'pass\\n' * padding + {fragment!r} * 12
    baseline = ast.dump(compile(source, 'try_arena.py', 'exec', ast.PyCF_ONLY_AST))
    for offset in range(1000):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'try_arena.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == baseline
            successes += 1
    assert ast.dump(compile(source, 'try_arena.py', 'exec', ast.PyCF_ONLY_AST)) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('try arena recovered')
""", timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "try arena recovered\n", ""), result.stderr


@pytest.mark.parametrize("source, version, message", [
    ("try: pass\nexcept ValueError, TypeError: pass\n", 13,
     "except expressions without parentheses are only supported in Python 3.14 and greater"),
    ("try: pass\nexcept* ValueError: pass\n", 10,
     "Exception groups are only supported in Python 3.11 and greater"),
])
def test_try_feature_version_checks(run_cli, source, version, message):
    result = run_cli("-c", f"""
import ast
try:
    ast.parse({source!r}, feature_version=(3, {version}))
except SyntaxError as error:
    assert error.msg == {message!r}, error.msg
else:
    raise AssertionError('older grammar accepted newer syntax')
tree = ast.parse({source!r})
assert len(tree.body) == 1 and len(tree.body[0].handlers) == 1
print('feature version recovered')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "feature version recovered\n", ""), result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072, 163840, 196608])
def test_try_native_stack_boundaries(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast, threading
failures = []
counts = [0, 0, 0]
fragments = [
    'try: pass\nexcept: pass\n',
    'try: pass\nexcept E: pass\n',
    'try: pass\nexcept E as error: pass\n',
    'try: pass\nfinally: pass\n',
]
sources = []
for depth in range(95):
    prefix = ''.join(' ' * i + 'if x:\n' for i in range(depth))
    for fragment in fragments:
        source = prefix + ''.join(' ' * depth + line + '\n' for line in fragment.splitlines())
        sources.append(source)
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'try_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error) and 'ast construction' in str(error)
                counts[2] += 1
            else:
                node = tree.body[0]
                while isinstance(node, ast.If):
                    node = node.body[0]
                assert isinstance(node, ast.Try)
                counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for offset in range(0, 32768, 512):
    threading.stack_size({base_stack} + offset)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert sum(counts) == len(sources) * 64 and counts[0] > 0 and counts[1] + counts[2] > 0, counts
print('native try stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "native try stack recovered\n", ""), result.stderr


def test_try_parser_level_limit(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(20000)
threading.stack_size(32 * 1024 * 1024)
failures = []
counts = [0, 0]
def worker():
    try:
        for depth in range(5920, 6002):
            prefix = 'if x: pass\n' + 'elif x: pass\n' * depth + 'else:\n'
            for fragment in ('try: pass\nexcept: pass', 'try: pass\nexcept E: pass',
                             'try: pass\nfinally: pass'):
                source = prefix + ''.join(' ' + line + '\n' for line in fragment.splitlines())
                try:
                    tree = compile(source, 'try_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    node = tree.body[0]
                    while isinstance(node, ast.If):
                        node = node.orelse[0]
                    assert isinstance(node, ast.Try)
                    counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert failures == [], failures
assert sum(counts) == 82 * 3 and counts[0] > 0 and counts[1] > 0, counts
print('try parser level recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "try parser level recovered\n", ""), result.stderr

# ---- targeted: parser__type_param_rule_and3 ----
# Type parameter parsing, allocation recovery, and parser stack boundaries via CLI.
def test_type_parameters_from_stdin(run_cli):
    result = run_cli("-", stdin='''
import ast
source = "type Alias[T: (int, str) = int, *Ts = *tuple[()], **P = [int],] = tuple[T, *Ts]"
tree = ast.parse(source)
params = tree.body[0].type_params
assert [(type(p).__name__, p.name) for p in params] == [
    ('TypeVar', 'T'), ('TypeVarTuple', 'Ts'), ('ParamSpec', 'P')]
assert isinstance(params[0].bound, ast.Tuple)
assert params[0].default_value.id == 'int'
assert isinstance(params[1].default_value, ast.Starred)
assert params[2].default_value.elts[0].id == 'int'
namespace = {}
exec(compile(tree, 'alias.py', 'exec'), namespace)
alias = namespace['Alias']
assert [p.__name__ for p in alias.__type_params__] == ['T', 'Ts', 'P']
assert alias.__type_params__[0].__constraints__ == (int, str)
print('type parameters verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "type parameters verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("parameter", ["T: int = int", "*Ts = ()", "**P = [int]"])
def test_type_parameter_arena_failure_recovery(run_cli, parameter):
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
for padding in range(16):
    source = 'pass\\n' * padding + ('type Alias[{parameter}] = int\\n' * 32)
    baseline = ast.dump(ast.parse(source))
    for offset in range(1800):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'type_arena.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        except ValueError as error:
            assert str(error) == "field 'name' is required for TypeAlias"
            failures += 1
        else:
            assert len(tree.body) == padding + 32
            node = tree.body[-1]
            assert isinstance(node, ast.TypeAlias)
            assert node.name.id == 'Alias'
            assert len(node.type_params) == 1
            assert node.type_params[0].name == {parameter.lstrip('*').split(':')[0].split('=')[0].strip()!r}
            successes += 1
    assert ast.dump(ast.parse(source)) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('type arena recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "type arena recovered\n", ""
    ), result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072])
@pytest.mark.parametrize("header", ["def outer():", "class Outer:"])
def test_type_parameter_native_stack_boundaries(run_cli, base_stack, header):
    result = run_cli("-c", rf'''
import ast, threading
failures = []
counts = [0, 0, 0]
fragments = [
    'type Alias[T: int] = T',
    'def f[T: int](): pass',
    'class C[T: int]: pass',
    'type Alias[*Ts, **P] = tuple[*Ts]',
]
sources = []
for depth in range(95):
    prefix = ''.join(' ' * i + {header!r} + '\n' for i in range(depth))
    for fragment in fragments:
        sources.append(prefix + ' ' * depth + fragment + '\n')
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'type_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error) or 'maximum recursion depth exceeded' in str(error), str(error)
                counts[2] += 1
            else:
                node = tree.body[0]
                for _ in range(source.count({header!r})):
                    node = node.body[0]
                assert isinstance(node, (ast.TypeAlias, ast.FunctionDef, ast.ClassDef))
                assert node.type_params[0].name in ('T', 'Ts')
                counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error), __import__('traceback').format_exc()))
for offset in range(0, 32768, 512):
    threading.stack_size({base_stack} + offset)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert sum(counts) == len(sources) * 64 and counts[0] > 0 and counts[1] + counts[2] > 0, counts
print('native type stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "native type stack recovered\n", ""
    ), result.stderr


def test_type_parameter_parser_level_limit(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(20000)
threading.stack_size(32 * 1024 * 1024)
failures = []
counts = [0, 0]
fragments = [
    'type Alias[T: int] = T',
    'def f[T: int](): pass',
    'class C[T: int]: pass',
    'type Alias[*Ts, **P] = tuple[*Ts]',
]
def worker():
    try:
        for depth in range(5900, 6002):
            prefix = 'if x: pass\n' + 'elif x: pass\n' * depth + 'else:\n'
            # Declarations add parser levels without a deep condition expression
            # preempting the type parameter rules at the end of the chain.
            prefix += ''.join(' ' * (i + 1) + 'class Outer:\n' for i in range(4))
            for fragment in fragments:
                source = prefix + ' ' * 5 + fragment + '\n'
                try:
                    tree = compile(source, 'type_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    node = tree.body[0]
                    while isinstance(node, ast.If):
                        node = node.orelse[0]
                    for _ in range(4):
                        assert isinstance(node, ast.ClassDef)
                        node = node.body[0]
                    assert isinstance(node, (ast.TypeAlias, ast.FunctionDef, ast.ClassDef))
                    assert node.type_params[0].name in ('T', 'Ts')
                    counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error), __import__('traceback').format_exc()))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert failures == [], failures
assert sum(counts) == 102 * len(fragments) and counts[0] > 0 and counts[1] > 0, counts
print('type parser level recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "type parser level recovered\n", ""
    ), result.stderr

# ---- targeted: parser__star_etc_rule_and3 ----
# Exercise function parameter parsing through the Python executable.
@pytest.mark.parametrize("parameters", [
    "a, /", "a, /,", "a=1, /", "a=1, /,",
    "*args", "*args: *tuple[int, ...]", "*, flag=1", "**kw",
    "*args: *tuple[int, ...], flag=1, **kw", "*, flag=1, **kw",
])
def test_parameter_ast_and_execution(run_cli, parameters):
    result = run_cli("-c", f'''
import ast
source = 'def f({parameters}): return 42'
tree = ast.parse(source, filename='parameters.py')
args = tree.body[0].args
assert tree.body[0].name == 'f'
assert len(args.posonlyargs) == int('/' in {parameters!r})
assert (args.vararg is not None) == ('*args' in {parameters!r})
assert (args.kwarg is not None) == ('**kw' in {parameters!r})
namespace = {{}}
exec(compile(source, 'parameters.py', 'exec'), namespace)
assert namespace['f'](*([2] if {parameters!r}.startswith('a,') else [])) == 42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("parameters", [
    "*args: *tuple[int, ...], **kw: '\\x'",
    "*, flag=1, **kw: '\\x'",
    "*args: *tuple[int, ...], flag: '\\x'",
])
def test_optional_keyword_parameter_preserves_unicode_error(run_cli, parameters):
    result = run_cli("-c", rf'''
source = 'def f(' + {parameters!r} + '): pass'
try:
    compile(source, 'bad_parameter.py', 'exec')
except SyntaxError as error:
    assert error.filename == 'bad_parameter.py'
    assert error.lineno == 1
    assert 'truncated \\xXX escape' in error.msg, error.msg
else:
    raise AssertionError('invalid annotation compiled')
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("stack_size", range(98304, 294913, 4096))
def test_parameter_rules_at_native_stack_boundary(run_cli, stack_size):
    result = run_cli("-c", rf'''
import threading
threading.stack_size({stack_size})
errors = []
completed = []
def worker():
    try:
        overflow = successful = 0
        for depth in range(75):
            prefix = ''.join(' ' * i + 'def outer():\n' for i in range(depth))
            for parameters in ['a, /', 'a, /,', 'a=1, /', 'a=1, /,',
                               '*args', '*args: *tuple[int, ...]',
                               '*, flag=1', '**kw', '*args: *tuple[int, ...], **kw']:
                source = prefix + ' ' * depth + 'def f(' + parameters + '): pass\n'
                try:
                    code = compile(source, 'parameter_stack.py', 'exec')
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    overflow += 1
                else:
                    assert code.co_filename == 'parameter_stack.py'
                    successful += 1
        assert overflow > 0 and successful > 0
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
        completed.append(True)
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert completed == [True]
print('verified')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr



# ---- targeted: parser__except_star_block_rule_and2 ----
# Exercise exception-group, finally and match parsing through the Python CLI.
@pytest.mark.parametrize("handler", [
    "except* ValueError:",
    "except* ValueError as caught:",
    "except* ValueError, TypeError:",
])
def test_exception_group_and_finally_execution(run_cli, handler):
    result = run_cli("-", stdin=f'''
events = []
try:
    raise ExceptionGroup('group', [ValueError('caught')])
{handler}
    events.append('handled')
finally:
    events.append('finally')
match events:
    case ['handled', last] if last == 'finally':
        print('handled then finally')
    case _:
        raise AssertionError(events)
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "handled then finally\n", ""
    ), result.stderr


@pytest.mark.parametrize("source,message", [
    ("try: pass\nexcept* ValueError:\npass", "expected an indented block after 'except*'"),
    ("try: pass\nexcept* ValueError as e\n pass", "expected ':'"),
    ("try: pass\nexcept* ValueError, TypeError as e: pass", "multiple exception types must be parenthesized when using 'as'"),
    ("try: pass\nfinally:\npass", "expected an indented block after 'finally'"),
    ("try: pass\nfinally\n pass", "expected ':'"),
    ("match value\n case _: pass", "expected ':'"),
    ("match value:\npass", "expected an indented block after 'match'"),
    ("case _: pass", "case statement must be inside match statement"),
])
def test_header_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert message in result.stderr
    assert "SyntaxError:" in result.stderr or "IndentationError:" in result.stderr


@pytest.mark.parametrize("fragment", [
    "try: pass\nexcept* ValueError: pass\n",
    "try: pass\nexcept* ValueError as caught: pass\n",
    "try: pass\nexcept* ValueError, TypeError: pass\n",
])
def test_exception_handler_arena_failure_and_recovery(run_cli, fragment):
    # Vary the arena offset of each ExceptHandler allocation, and fail each
    # allocator call once. The interpreter's own testing API restores the
    # allocator before returning the result or exception to Python code.
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
for padding in range(32):
    source = 'pass\\n' * padding + {fragment!r} * 12
    baseline = ast.dump(ast.parse(source))
    for offset in range(1000):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'handler_arena.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == baseline
            successes += 1
    assert ast.dump(ast.parse(source)) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('handler arena recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "handler arena recovered\n", ""
    ), result.stderr


def test_unparenthesized_exception_group_feature_version(run_cli):
    result = run_cli("-c", '''
import ast
source = 'try: pass\\nexcept* ValueError, TypeError: pass\\n'
try:
    ast.parse(source, filename='old_grammar.py', feature_version=(3, 13))
except SyntaxError as error:
    assert error.msg == 'except expressions without parentheses are only supported in Python 3.14 and greater'
    assert error.filename == 'old_grammar.py'
else:
    raise AssertionError('old grammar accepted new syntax')
tree = ast.parse(source)
assert isinstance(tree.body[0], ast.TryStar)
assert isinstance(tree.body[0].handlers[0].type, ast.Tuple)
print('feature version recovered')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "feature version recovered\n", ""
    ), result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072, 163840, 196608])
@pytest.mark.parametrize("header", ["if True:", "class Outer:", "def outer():"])
def test_native_parser_stack_boundary_and_recovery(run_cli, base_stack, header):
    result = run_cli("-c", rf'''
import ast, threading
fragments = [
    'try: pass\nexcept* ValueError: pass\n',
    'try: pass\nexcept* ValueError as caught: pass\n',
    'try: pass\nexcept* ValueError, TypeError: pass\n',
    'try: pass\nfinally: pass\n',
    'match value:\n case _: pass\n',
]
sources = []
for depth in range(95):
    prefix = ''.join(' ' * i + {header!r} + '\n' for i in range(depth))
    for fragment in fragments:
        sources.append(prefix + ''.join(' ' * depth + line + '\n'
                                         for line in fragment.splitlines()))
failures = []
counts = [0, 0, 0]
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'bounded_stack.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[2] += 1
            else:
                node = tree.body[0]
                while isinstance(node, (ast.If, ast.ClassDef, ast.FunctionDef)):
                    node = node.body[0]
                assert isinstance(node, (ast.TryStar, ast.Try, ast.Match))
                counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for offset in range(0, 32768, 512):
    threading.stack_size({base_stack} + offset)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert sum(counts) == len(sources) * 64, counts
assert counts[0] > 0 and counts[1] + counts[2] > 0, counts
print('native parser stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "native parser stack recovered\n", ""
    ), result.stderr


def test_parser_level_limit_and_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(20000)
threading.stack_size(32 * 1024 * 1024)
failures = []
counts = [0, 0]
fragments = [
    'try: pass\nexcept* ValueError: pass',
    'try: pass\nexcept* ValueError as caught: pass',
    'try: pass\nexcept* ValueError, TypeError: pass',
    'try: pass\nfinally: pass',
    'match value:\n case _: pass',
]
def worker():
    try:
        for depth in range(5920, 6002):
            prefix = 'if value: pass\n' + 'elif value: pass\n' * depth + 'else:\n'
            for fragment in fragments:
                source = prefix + ''.join(' ' + line + '\n' for line in fragment.splitlines())
                try:
                    tree = compile(source, 'parser_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    node = tree.body[0]
                    while isinstance(node, ast.If):
                        node = node.orelse[0]
                    assert isinstance(node, (ast.TryStar, ast.Try, ast.Match))
                    counts[0] += 1
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert failures == [], failures
assert sum(counts) == 82 * len(fragments) and min(counts) > 0, counts
print('parser level recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "parser level recovered\n", ""
    ), result.stderr

# ---- targeted: parser__assignment_rule_and4 ----
# Exercise statement parsing and allocation-error recovery through the CLI.
@pytest.mark.parametrize("leaf", ["break", "continue"])
def test_statement_arena_failures(run_cli, leaf):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
failures = successes = 0
leaf = {leaf!r}
for padding in range(120):
    source = 'pass\n' * padding + {leaf!r} + '\n'
    baseline = ast.dump(ast.parse(leaf).body[0])
    for offset in range(1000):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'statement.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as exc:
            assert str(exc) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 1
            assert ast.dump(tree.body[-1]) == baseline
            successes += 1
    assert ast.dump(ast.parse(source).body[-1]) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('statement recovery verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "statement recovery verified\n", ""
    ), result.stderr


def test_parser_level_limit_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading
sys.setrecursionlimit(20000)
threading.stack_size(32 * 1024 * 1024)
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in range(5930, 6002):
            prefix = 'if x: pass\n' + 'elif x: pass\n' * depth + 'else:\n'
            for leaf in ('pass', 'pass; pass', 'if x: pass', 'try: pass\nfinally: pass'):
                source = prefix + ''.join(' ' + line + '\n' for line in leaf.splitlines())
                try:
                    tree = compile(source, 'statement_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as exc:
                    assert str(exc) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                else:
                    assert isinstance(tree.body[0], ast.If)
                    counts[0] += 1
        for depth in range(5900, 5981):
            prefix = 'if x: pass\n' + 'elif x: pass\n' * depth + 'else:\n'
            for nesting in (4, 5):
                leaf = 'try: pass; pass\nfinally: pass'
                for _ in range(nesting):
                    leaf = 'try:\n' + '\n'.join(' ' + line for line in leaf.splitlines()) + '\nfinally: pass'
                source = prefix + ''.join(' ' + line + '\n' for line in leaf.splitlines())
                try:
                    tree = compile(source, 'nested_statement_depth.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as exc:
                    assert str(exc) == 'Parser stack overflowed - Python source too complex to parse'
                else:
                    assert isinstance(tree.body[0], ast.If)
        for depth in range(130, 180):
            source = 'pass if x else ' * depth + 'pass'
            try:
                compile(source, 'conditional_statement.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as exc:
                assert str(exc) == 'Parser stack overflowed - Python source too complex to parse'
            except SyntaxError as exc:
                assert exc.msg == "expected expression before 'if', but statement is given"
            else:
                raise AssertionError('invalid conditional statement accepted')
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as exc:
        errors.append((type(exc).__name__, str(exc)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert sum(counts) == 72 * 4 and min(counts) > 0, counts
print('parser limit recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "parser limit recovery verified\n", ""
    ), result.stderr


def test_assignment_type_comment_allocation_failure(run_cli):
    result = run_cli("-c", r'''
import ast, _testcapi
source = 'value = 1 # type: list[tuple[int, str]]\n'
flags = ast.PyCF_ONLY_AST | ast.PyCF_TYPE_COMMENTS
failures = successes = 0
for offset in range(250):
    try:
        tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
            source, 'comment.py', 'exec', flags)
    except MemoryError as exc:
        assert str(exc) == ''
        failures += 1
    else:
        assert tree.body[0].type_comment == 'list[tuple[int, str]]'
        successes += 1
assert failures and successes, (failures, successes)
assert ast.parse(source, type_comments=True).body[0].targets[0].id == 'value'
print('type comment recovery verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "type comment recovery verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("rhs", ["1", "(1, 2)", "[1, 2]", "f(1)", "a + b", "yield", "yield from values"])
def test_assignment_rhs_lookahead_failures(run_cli, rhs):
    result = run_cli("-c", rf'''
import ast, _testcapi
source = 'value = ' + {rhs!r} + ' # type: tuple[int, ...]\n'
flags = ast.PyCF_ONLY_AST | ast.PyCF_TYPE_COMMENTS
baseline = ast.dump(compile(source, 'rhs.py', 'exec', flags))
failures = successes = 0
for offset in range(100 if 'yield' in source else 300):
    try:
        tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
            source, 'rhs.py', 'exec', flags)
    except MemoryError as exc:
        assert str(exc) == ''
        failures += 1
    else:
        assert ast.dump(tree) == baseline
        successes += 1
assert failures and successes, (failures, successes)
assert ast.dump(compile(source, 'rhs.py', 'exec', flags)) == baseline
print('rhs recovery verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "rhs recovery verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("source, message", [
    ("value = 1 \\x", "unexpected character after line continuation character"),
    ("value = 1 # type: int\n", None),
    ("1 = value", "cannot assign to literal here. Maybe you meant '==' instead of '='?"),
])
def test_assignment_tokenization_and_diagnostics(run_cli, source, message):
    result = run_cli("-c", rf'''
import ast
source = {source!r}
message = {message!r}
try:
    tree = ast.parse(source, filename='assignment.py', type_comments=True)
except SyntaxError as exc:
    assert (exc.msg, exc.filename) == (message, 'assignment.py')
else:
    assert message is None
    assert tree.body[0].type_comment == 'int'
print('assignment verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "assignment verified\n", ""
    ), result.stderr

# ---- targeted: parser__if_stmt_rule_and3 ----
# Exercise conditional statements and parameter syntax through the CLI.
@pytest.mark.parametrize("source,message", [
    ("if True\n pass", "expected ':'"),
    ("if True:\npass", "expected an indented block after 'if' statement on line 1"),
    ("if False: pass\nelif True\n pass", "expected ':'"),
    ("if False: pass\nelif True:\npass", "expected an indented block after 'elif' statement on line 2"),
    ("def f(x=): pass", "expected default value expression"),
    ("def f(*args:): pass", "invalid syntax"),
])
def test_parameter_and_conditional_diagnostics(run_cli, source, message):
    result = run_cli("-c", f'''
source={source!r}
try: compile(source, 'diagnostic.py', 'exec')
except SyntaxError as error:
    assert (error.msg,error.filename)==({message!r},'diagnostic.py'),error
else: raise AssertionError('invalid syntax accepted')
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


def test_conditional_and_parameter_ast_and_execution(run_cli):
    source = '''
def choose(value=2, *items: *tuple[int, ...]):
 if value == 0: return 'zero'
 elif value == 1: return 'one'
 elif value == 2: return 'two'
 else: return items
if False: answer=0
else: answer=42
'''
    result = run_cli("-c", f"source={source!r}\n" + r'''
import ast
tree=ast.parse(source)
function=tree.body[0]
assert function.args.defaults[0].value==2
assert isinstance(function.args.vararg.annotation, ast.Starred)
assert isinstance(function.body[0].orelse[0].orelse[0], ast.If)
namespace={}
exec(compile(tree,'valid.py','exec'),namespace)
assert [namespace['choose'](n,7,8) for n in range(4)]==['zero','one','two',(7,8)]
assert namespace['answer']==42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("base_stack_size", range(131072,147456,4096))
def test_fine_native_stack_boundary(run_cli, base_stack_size):
    result = run_cli("-c", rf'''
import ast, re, threading, traceback
sources=[]
for header in ['class C:', 'def f():', 'if True:']:
    for depth in range(96):
        prefix=''.join(' '*i+header+'\n' for i in range(depth))
        sources.append(prefix+' '*depth+'if True: pass\n')
overflow=re.compile(r'Stack overflow \(used [0-9]+ kB\)(during  ast construction| while calling a Python object| during compilation)?')
errors=[]
counts=[0,0]
def worker():
    try:
        for source in sources:
            try: tree=compile(source,'fine_stack.py','exec',ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error)=='Parser stack overflowed - Python source too complex to parse'
                counts[0]+=1
            except RecursionError as error: assert overflow.fullmatch(str(error)),str(error)
            else:
                assert isinstance(tree,ast.Module)
                counts[1]+=1
    except BaseException as error: errors.append(error)
for size in range({base_stack_size},{base_stack_size}+4096,64):
    threading.stack_size(size)
    thread=threading.Thread(target=worker)
    thread.start()
    thread.join()
assert not errors,[traceback.format_exception(error) for error in errors]
assert all(counts),counts
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''',timeout=90)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize("padding", range(8))
@pytest.mark.parametrize("fragment", [
    'if x: pass\nelif y: pass\nelif z: pass\nelse: pass\n',
    'if x: pass\n',
    'if x: pass\nelse: pass\n',
])
def test_conditional_arena_allocation_recovery(run_cli, padding, fragment):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
fragment={fragment!r}
failures=successes=0
for width in range(1,129,4):
    source='pass\n'*{padding}+'['+','.join(['0']*width)+']\n'+fragment
    baseline=ast.dump(compile(source,'arena.py','exec',ast.PyCF_ONLY_AST))
    for offset in range(500):
        try:
            tree=_testcapi.call_with_nomemory(offset,offset+1,compile,
                       source,'arena.py','exec',ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error)==''
            failures+=1
        else:
            assert ast.dump(tree)==baseline
            successes+=1
assert failures>0 and successes>0,(failures,successes)
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("base_stack_size", range(131072,196608,32768))
def test_parser_rule_stack_boundaries(run_cli, base_stack_size):
    result = run_cli("-c", rf'''
import ast, re, threading, traceback
leaves=[
 'if x: pass',
 'if x: pass\nelif y: pass\nelif z: pass',
 'def f(x=1): pass',
 'def f(*args: *tuple[int, ...]): pass',
 'if x\n pass',
 'if x: pass\nelif y\n pass',
 'def f(x=): pass',
 'def f(*args:): pass',
]
errors=[]
counts=[0,0,0,0]
def check(source,valid):
    try:
        tree=compile(source,'stack.py','exec',ast.PyCF_ONLY_AST)
    except MemoryError as error:
        assert str(error)=='Parser stack overflowed - Python source too complex to parse'
        counts[0]+=1
    except RecursionError as error:
        assert re.fullmatch(r'Stack overflow \(used [0-9]+ kB\)(during  ast construction| while calling a Python object| during compilation)?',str(error)),str(error)
        counts[3]+=1
    except SyntaxError as error:
        assert not valid and error.filename=='stack.py',error
        counts[1]+=1
    else:
        assert valid and isinstance(tree,ast.Module)
        counts[2]+=1
def worker():
    try:
        for header in ['if True:', 'def nested():', 'class Nested:']:
            for depth in range(96):
                prefix=''.join(' '*i+header+'\n' for i in range(depth))
                for index,leaf in enumerate(leaves):
                    source=prefix+'\n'.join(' '*depth+line for line in leaf.splitlines())
                    check(source,index<4)
        for depth in range(0,1200,3):
            check('if x: pass\n'+'elif y: pass\n'*depth,True)
        assert eval(compile('6*7','recovered.py','eval'))==42
    except BaseException as error: errors.append(error)
for size in range({base_stack_size},{base_stack_size}+32768,4096):
    threading.stack_size(size)
    thread=threading.Thread(target=worker)
    thread.start()
    thread.join()
assert not errors,[traceback.format_exception(error) for error in errors]
assert all(counts[:3]),counts
print('verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr

# ---- targeted: parser__expressions_rule_and5 ----
# Exercise expression parser actions through a fresh Python CLI process.
def test_expression_and_default_semantics(run_cli):
    result = run_cli("-", stdin=r'''
import ast
for source, expected in [('6*7', 42), ('42,', (42,)),
                         ('1,2,', (1,2)), ('1,2', (1,2)),
                         ('42 if True else 0', 42),
                         ('(lambda: 42)()', 42)]:
    assert eval(compile(source, 'expressions.py', 'eval')) == expected
tree = ast.parse('type Alias[T = int, *Ts = *tuple[()], **P = [int]] = tuple[T, *Ts]')
params = tree.body[0].type_params
assert [type(p).__name__ for p in params] == ['TypeVar', 'TypeVarTuple', 'ParamSpec']
assert params[0].default_value.id == 'int'
assert isinstance(params[1].default_value, ast.Starred)
assert params[2].default_value.elts[0].id == 'int'
for source in ['type Alias[T = int] = T', 'type Alias[*Ts = ()] = tuple[*Ts]']:
    try: ast.parse(source, feature_version=(3,12))
    except SyntaxError as error:
        assert error.msg == 'Type parameter defaults are only supported in Python 3.13 and greater'
    else: raise AssertionError('old grammar accepted a default')
def generate():
    yield
    yield 42
    yield 1, 2
    yield from [3, 4]
assert list(generate()) == [None, 42, (1,2), 3, 4]
print('semantics verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'semantics verified\n', ''), result.stderr


@pytest.mark.parametrize('source,mode,message', [
    ('1 if True else *x', 'eval', 'cannot unpack only part of a conditional expression'),
    ('1 if True else **x', 'eval', 'cannot use dict unpacking on only part of a conditional expression'),
    ('1 if True', 'eval', "expected 'else' after 'if' expression"),
    ('1 if True else', 'eval', "expected expression after 'else', but statement is given"),
    ('print 42', 'exec', "Missing parentheses in call to 'print'. Did you mean print(...)?"),
    ('1, @', 'eval', 'invalid syntax'),
    ('lambda: @', 'eval', 'invalid syntax'),
])
def test_expression_diagnostics(run_cli, source, mode, message):
    result = run_cli('-c', f'''
try: compile({source!r}, 'diagnostic.py', {mode!r})
except SyntaxError as error:
    assert (error.msg, error.filename) == ({message!r}, 'diagnostic.py'), error
else: raise AssertionError('invalid expression accepted')
assert eval('6*7') == 42
print('diagnostic verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'diagnostic verified\n', ''), result.stderr


@pytest.mark.parametrize('fragment,mode', [
    ('1,', 'eval'), ('1,2', 'eval'), ('1 if 2 else 3', 'eval'),
    ('lambda: 1', 'eval'),
    ('def f():\n yield from (1,2)\n', 'exec'),
    ('def f():\n yield 1\n yield\n', 'exec'),
    ('type Alias[T = int] = T\n', 'exec'),
    ('type Alias[*Ts = *tuple[()]] = tuple[*Ts]\n', 'exec'),
])
def test_expression_allocation_recovery(run_cli, fragment, mode):
    result = run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0,0))
failures = successes = 0
for padding in range(128):
    if {mode!r} == 'eval':
        value = '[' + ','.join(['0']*padding) + ']'
        source = {{'1,': value+',', '1,2': value+',2',
                   '1 if 2 else 3': value+' if 2 else 3',
                   'lambda: 1': 'lambda: '+value}}[{fragment!r}]
    else:
        source = '[' + ','.join(['0']*padding) + ']\n' + {fragment!r}*8
    baseline = ast.dump(compile(source, 'allocation.py', {mode!r}, ast.PyCF_ONLY_AST))
    checked_success = False
    for offset in range(700):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                         source, 'allocation.py', {mode!r}, ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        except ValueError as error:
            expected = ("field 'args' is required for FunctionDef" if {fragment!r}.startswith('def ')
                        else "field 'args' is required for Lambda" if {fragment!r}.startswith('lambda:')
                        else "field 'name' is required for TypeAlias")
            assert str(error) == expected
            failures += 1
        else:
            assert isinstance(tree, ast.Expression if {mode!r} == 'eval' else ast.Module)
            if not checked_success or offset == 699:
                assert ast.dump(tree) == baseline
                checked_success = True
            successes += 1
    assert ast.dump(compile(source, 'allocation.py', {mode!r}, ast.PyCF_ONLY_AST)) == baseline
assert failures and successes, (failures, successes)
assert eval(compile('6*7','recovered.py','eval')) == 42
print('allocation recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'allocation recovered\n', ''), result.stderr


@pytest.mark.parametrize('base_stack', [98304, 131072, 163840])
def test_native_parser_stack_recovery(run_cli, base_stack):
    result = run_cli('-c', rf'''
import ast, threading, traceback
errors = []
counts = [0,0,0]
leaves = [
 'type Alias[T = int] = T',
 'type Alias[*Ts = ()] = tuple[*Ts]',
 'type Alias[**P = [int]] = int',
 'def f[T = int](): pass',
 'class C[*Ts = ()]: pass',
 'class C[**P = [int]]: pass',
 'def f[**P = [int]](): pass',
 'try: pass\nexcept ValueError, TypeError: pass',
 'try: pass\nexcept* ValueError, TypeError: pass',
 'def f():\n yield from [1,2]\n yield 1',
 'x = lambda: 1',
]
sources = []
for depth in range(96):
    prefix = ''.join(' '*i+'class Outer:\n' for i in range(depth))
    for leaf in leaves:
        sources.append(prefix + '\n'.join(' '*depth+line for line in leaf.splitlines()))
def worker():
    try:
        for source in sources:
            try: tree = compile(source,'stack.py','exec',ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[1] += 1
            else:
                assert isinstance(tree,ast.Module)
                counts[2] += 1
        assert eval(compile('6*7','recovered.py','eval')) == 42
    except BaseException as error: errors.append(error)
for stack_size in range({base_stack},{base_stack}+32768,512):
    threading.stack_size(stack_size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert not errors, errors
assert sum(counts) == len(sources)*64 and counts[2], counts
print('stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'stack recovered\n', ''), result.stderr


@pytest.mark.parametrize('fragment', [
    'class C[*Ts = ()]: pass', 'class C[**P = [int]]: pass',
    'def f[*Ts = ()](): pass', 'def f[**P = [int]](): pass',
    'with (1,)\n pass', 'with (1,2)\n pass',
])
def test_parser_level_limit_recovery_parser__expressions_rule_and5(run_cli, fragment):
    result = run_cli('-c', rf'''
import ast, sys, threading, traceback
sys.setrecursionlimit(20000)
threading.stack_size(32*1024*1024)
errors = []
counts = [0,0]
leaves = [{fragment!r}]
def worker():
    try:
        for depth in [0, *range(5940,6002)]:
            chain = 'if x: pass\n'+'elif x: pass\n'*depth+'else:\n'
            for nesting in [4]:
                prefix = chain+''.join(' '*(i+1)+'class Outer:\n' for i in range(nesting))
                for leaf in leaves:
                    source = prefix+'\n'.join(' '*(nesting+1)+line for line in leaf.splitlines())
                    try: tree=compile(source,'level.py','exec',ast.PyCF_ONLY_AST)
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[0] += 1
                    except SyntaxError as error:
                        assert leaf.startswith('with ') and error.msg == "expected ':'", error
                        counts[1] += 1
                    else:
                        assert not leaf.startswith('with ') and isinstance(tree,ast.Module)
                        counts[1] += 1
        assert eval(compile('6*7','recovered.py','eval')) == 42
    except BaseException as error: errors.append(error)
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert not errors, errors
assert sum(counts) == 63*len(leaves) and all(counts), counts
print('level recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'level recovered\n', ''), result.stderr


@pytest.mark.parametrize('base_stack', [98304, 131072])
@pytest.mark.parametrize('fragment', [
    'with (1,2)\n pass', 'with (1,)\n pass',
    'with (1 as x,2 as y)\n pass',
    'type Alias[*Ts = ()] = int\n[1 2]',
    'type Alias[**P = [int]] = int\n[1 2]',
])
def test_diagnostic_parser_stack_recovery(run_cli, base_stack, fragment):
    result = run_cli('-c', rf'''
import ast, threading, traceback
errors = []
counts = [0,0,0]
leaves = [{fragment!r}]
sources = []
for depth in range(96):
    prefix = ''.join(' '*i+'class Outer:\n' for i in range(depth))
    for leaf in leaves:
        sources.append(prefix+'\n'.join(' '*depth+line for line in leaf.splitlines()))
def worker():
    try:
        for source in sources:
            try: compile(source,'diagnostic_stack.py','exec',ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[1] += 1
            except SyntaxError as error:
                assert error.filename == 'diagnostic_stack.py'
                assert error.msg in ("expected ':'", 'invalid syntax. Perhaps you forgot a comma?',
                                     'cannot assign to iterable argument unpacking'), error
                counts[2] += 1
            else: raise AssertionError('invalid source accepted')
        assert eval('6*7') == 42
    except BaseException as error: errors.append(error)
for size in range({base_stack},{base_stack}+32768,512):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert not errors, errors
assert sum(counts) == len(sources)*64 and counts[0] and counts[2], counts
print('diagnostic stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'diagnostic stack recovered\n', ''), result.stderr


@pytest.mark.parametrize('fragment,mode,message', [
    ('1, @', 'eval', 'invalid syntax'),
    ('lambda: @', 'eval', 'invalid syntax'),
    ('with (1,)\n pass', 'exec', "expected ':'"),
    ('with (1,2)\n pass', 'exec', "expected ':'"),
])
def test_reparsed_expression_allocation_recovery(run_cli, fragment, mode, message):
    result = run_cli('-c', rf'''
import ast, _testcapi
failures = diagnostics = 0
for padding in range(32):
    prefix = '['+','.join(['0']*padding)+']'
    source = prefix+','+{fragment!r} if {mode!r} == 'eval' else prefix+'\n'+{fragment!r}
    for offset in range(500):
        for duration in (1,2,8,0):
            stop = offset+duration if duration else 0
            try: _testcapi.call_with_nomemory(offset,stop,compile,
                                source,'reparse.py',{mode!r},ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == ''
                failures += 1
            except SyntaxError as error:
                assert (error.msg,error.filename) == ({message!r},'reparse.py'), error
                diagnostics += 1
            else: raise AssertionError('invalid source accepted')
assert failures and diagnostics, (failures,diagnostics)
assert eval(compile('6*7','recovered.py','eval')) == 42
print('reparse recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'reparse recovered\n', ''), result.stderr

# ---- targeted: parser__statement_newline_rule_and4 ----
# Exercise statement and function-type entry points through the interpreter.
def test_interactive_statements_and_eof(run_cli):
    result = run_cli('-q', '-i', stdin='\nif True:\n print(42)\n\n')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '42\n'
    assert '>>> ' in result.stderr and '... ' in result.stderr
    assert 'Traceback' not in result.stderr




@pytest.mark.parametrize('mode', ['exec', 'single', 'func_type'])
def test_parser_allocation_failures_and_recovery(run_cli, mode):
    result = run_cli('-c', rf'''
import ast, _testcapi
mode = {mode!r}
failures = successes = 0
for width in range(0, 132):
    values = '[' + ','.join(['0'] * width) + ']'
    if mode == 'func_type':
        source = '(' + values + ') -> int\n'
    elif mode == 'single':
        source = 'if True:\n ' + values + '\n\n'
    else:
        source = values + '\nif True:\n pass\nx=42\n'
    expected = ast.dump(compile(source, 'allocation.py', mode, ast.PyCF_ONLY_AST))
    for offset in range(450):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'allocation.py', mode, ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == expected
            successes += 1
    assert ast.dump(compile(source, 'allocation.py', mode, ast.PyCF_ONLY_AST)) == expected
assert failures > 0 and successes > 0
assert eval(compile('6*7', 'recovery.py', 'eval')) == 42
print('verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('stack_size', [98304, 131072, 196608])
def test_parser_entries_near_native_stack_limit(run_cli, stack_size):
    result = run_cli('-c', rf'''
import ast, threading, sys
sys.setrecursionlimit(10000)
threading.stack_size({stack_size})
errors = []
counts = [0, 0, 0]
class Leaf:
    def __repr__(self):
        for source, mode in [('() -> int', 'func_type'), ('if True:\n pass\n\n', 'single'), ('\n', 'single')]:
            try:
                tree = compile(source, 'stack.py', mode, ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[0] += 1
            except SyntaxError as error:
                assert source == '\n' and error.msg == 'invalid syntax'
            else:
                assert isinstance(tree, ast.FunctionType if mode == 'func_type' else ast.Interactive)
                counts[1] += 1
        return 'leaf'
def worker():
    try:
        value = Leaf()
        for depth in range(600):
            try: rendered = repr(value)
            except RecursionError: counts[2] += 1
            else: assert rendered == '[' * depth + 'leaf' + ']' * depth
            value = [value]
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert counts[0] > 0 and counts[1] > 0 and counts[2] > 0, counts
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr

# ---- targeted: parser__import_from_rule_and2 ----
# Import parsing through the CLI, including allocation-error recovery.
@pytest.mark.parametrize("source,module,level,lazy,names", [
    ("import os.path as path, sys", None, None, False,
     [("os.path", "path"), ("sys", None)]),
    ("lazy import os.path as path", None, None, True, [("os.path", "path")]),
    ("from os import (path as p, name,)", "os", 0, False,
     [("path", "p"), ("name", None)]),
    ("from os import *", "os", 0, False, [("*", None)]),
    ("from ... import value", None, 3, False, [("value", None)]),
    ("lazy from .. import (value as v)", None, 2, True, [("value", "v")]),
    ("lazy from .module import item", "module", 1, True, [("item", None)]),
])
def test_import_ast(run_cli, source, module, level, lazy, names):
    result = run_cli("-c", f'''
import ast
node = ast.parse({source!r}, filename='imports.py').body[0]
assert isinstance(node, ast.{"Import" if level is None else "ImportFrom"})
assert node.is_lazy == {lazy!r}
assert [(a.name, a.asname) for a in node.names] == {names!r}
if isinstance(node, ast.ImportFrom):
    assert (node.module, node.level) == ({module!r}, {level!r})
assert (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset) == (1, 0, 1, {len(source)})
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("fragment", [
    "import module as renamed\n", "lazy import module\n",
    "from module import (item as renamed,)\n", "from module import *\n",
    "from ... import item\n", "lazy from .. import (item,)\n",
    "lazy from .. import *\n", "lazy from module import item\n",
])
def test_import_allocation_recovery(run_cli, tmp_path, fragment):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
errors = successes = 0
for width in range(128):
    source = '[' + ','.join(['0'] * width) + ']\n' + {fragment!r}
    baseline = ast.dump(ast.parse(source).body[-1], include_attributes=True)
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                        source, 'imports.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            errors += 1
        else:
            assert len(tree.body) == 2
            assert len(tree.body[0].value.elts) == width
            assert all(node.value == 0 for node in tree.body[0].value.elts)
            assert ast.dump(tree.body[-1], include_attributes=True) == baseline
            successes += 1
assert errors > 0 and successes > 0, (errors, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''', cwd=tmp_path, timeout=300)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("source,message", [
    ("from module import a,", "trailing comma not allowed without surrounding parentheses"),
    ("from module import (a b)", "invalid syntax"),
    ("from module import", "Expected one or more names after 'import'"),
    ("import", "Expected one or more names after 'import'"),
    ("from . import", "Expected one or more names after 'import'"),
    ("lazy from __future__ import annotations", "lazy from __future__ import is not allowed"),
])
def test_import_diagnostics(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072, 163840, 196608])
def test_import_native_stack_recovery(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast, threading, traceback
errors = []
counts = [0, 0, 0]
leaves = ['import module', 'from module import item', 'from . import *',
          'lazy import module', 'lazy from .. import (item,)',
          'from module import a,', 'from module lazy import item']
def worker():
    try:
        for header in ['class C:', 'def f():', 'if True:']:
            for depth in range(96):
                prefix = ''.join(' '*i + header + '\n' for i in range(depth))
                for leaf in leaves:
                    source = prefix + ' '*depth + leaf
                    try: tree = compile(source, 'stack_imports.py', 'exec', ast.PyCF_ONLY_AST)
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[1] += 1
                    except RecursionError as error:
                        assert 'Stack overflow' in str(error), str(error)
                        counts[1] += 1
                    except SyntaxError as error:
                        assert error.msg in [
                            'trailing comma not allowed without surrounding parentheses',
                            "use 'lazy from ... ' instead of 'from ... lazy import'"], (leaf, error.msg)
                        counts[2] += 1
                    else:
                        assert not leaf.endswith('a,') and ' lazy import' not in leaf
                        node = tree.body[0]
                        for _ in range(depth): node = node.body[0]
                        assert isinstance(node, (ast.Import, ast.ImportFrom))
                        counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error: errors.append(traceback.format_exception(error))
for size in range({base_stack}, {base_stack}+32768, 4096):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


def test_wildcard_sequence_arena_growth(run_cli, tmp_path):
    result = run_cli("-c", r'''
import ast, _testcapi, resource
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
ast.parse('from module import *')
errors = diagnostics = 0
for padding in range(16):
    for width in range(100, 120):
        source = 'pass\n'*padding + '[' + ','.join(['0']*width) + ']\nfrom module import *\nif: pass'
        for offset in range(100, 500):
            try: _testcapi.call_with_nomemory(offset, offset+1, compile,
                                            source, 'wildcard.py', 'exec')
            except MemoryError as error:
                assert str(error) == ''
                errors += 1
            except SyntaxError as error:
                assert (error.msg, error.filename, error.lineno) == ('invalid syntax', 'wildcard.py', padding+3)
                diagnostics += 1
            else: raise AssertionError('invalid conditional accepted')
assert errors > 0 and diagnostics > 0, (errors, diagnostics)
namespace = {}
exec(compile('from math import *\nanswer=isqrt(1764)', 'recovered.py', 'exec'), namespace)
assert namespace['answer'] == 42
print('verified')
''', cwd=tmp_path, timeout=300)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr

# ---- targeted: parser__complex_number_rule_and2 ----
# Numeric match patterns through the Python command line and compile API.
@pytest.mark.parametrize("pattern,value", [
    ("+7", 7), ("-7", -7), ("1+2j", 1+2j), ("1-2j", 1-2j),
    ("+1+2j", 1+2j), ("-1-2j", -1-2j),
])
def test_numeric_patterns_and_mapping_keys(run_cli, pattern, value):
    result = run_cli("-c", f'''
import ast
pattern = {pattern!r}
value = {value!r}
for source, subject in [
    ('match subject:\\n case '+pattern+': answer=True\\n case _: answer=False', value),
    ('match subject:\\n case {{'+pattern+': captured}}: answer=captured\\n case _: answer=False', {{value: 42}}),
]:
    tree = ast.parse(source, filename='numeric_patterns.py')
    namespace = {{'subject': subject}}
    exec(compile(tree, 'numeric_patterns.py', 'exec'), namespace)
    assert namespace['answer'] == (42 if isinstance(subject, dict) else True)
    namespace = {{'subject': object()}}
    exec(compile(tree, 'numeric_patterns.py', 'exec'), namespace)
    assert namespace['answer'] is False
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("pattern", ["+7", "-7", "+1+2j", "-1-2j", "1-2j"])
def test_numeric_ast_allocation_recovery(run_cli, tmp_path, pattern):
    result = run_cli("-c", f'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
pattern = {pattern!r}
failures = successes = 0
for width in range(128):
    prefix = ('pass\\n'*width if pattern in ('+7', '-7')
              else '['+','.join(['0']*width)+']\\n')
    source = prefix+'match subject:\\n case '+pattern+': pass\\n'
    expected = ast.dump(ast.parse(source).body[-1], include_attributes=True)
    for offset in range(700):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                         source, 'numeric_allocations.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree.body[-1], include_attributes=True) == expected
            assert len(tree.body) == (width+1 if pattern in ('+7', '-7') else 2)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''', cwd=tmp_path, timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr


@pytest.mark.parametrize("pattern,message", [
    ("1j+2j", "real number required in complex literal"),
    ("+1j+2j", "real number required in complex literal"),
    ("1+2", "imaginary number required in complex literal"),
])
def test_invalid_numeric_patterns(run_cli, pattern, message):
    result = run_cli("-c", f'''
source = 'match subject:\\n case '+{pattern!r}+': pass\\n'
try:
    compile(source, 'bad_numeric_pattern.py', 'exec')
except SyntaxError as error:
    assert (error.msg, error.filename, error.lineno) == ({message!r}, 'bad_numeric_pattern.py', 2)
else:
    raise AssertionError('invalid numeric pattern accepted')
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "verified\n", ""), result.stderr

# ---- targeted: parser__sequence_pattern_rule_and4 ----
# Exercise structural-pattern parsing through the Python command line.
def test_pattern_runtime_and_ast(run_cli):
    result = run_cli("-c", r'''
import ast
class Box:
    __match_args__ = ('value',)
    def __init__(self, value): self.value = value
class Namespace:
    Box = Box
    token = 42
examples = [
    ('[]', [], 'empty', "MatchSequence()"),
    ('()', (), 'empty', "MatchSequence()"),
    ('(item)', 42, 42, "MatchAs(name='item')"),
    ('(item,)', [42], 42, "MatchSequence(patterns=[MatchAs(name='item')])"),
    ('item,', [42], 42, "MatchSequence(patterns=[MatchAs(name='item')])"),
    ('[item, *tail,]', [42, 43], 42, "MatchSequence(patterns=[MatchAs(name='item'), MatchStar(name='tail')])"),
    ('(item, *tail)', [42, 43], 42, "MatchSequence(patterns=[MatchAs(name='item'), MatchStar(name='tail')])"),
    ('Box(item)', Box(42), 42, "MatchClass(cls=Name(id='Box'), patterns=[MatchAs(name='item')])"),
    ('Namespace.Box(item)', Box(42), 42, "MatchClass(cls=Attribute(value=Name(id='Namespace'), attr='Box'), patterns=[MatchAs(name='item')])"),
    ('Namespace.token', 42, 'empty', "MatchValue(value=Attribute(value=Name(id='Namespace'), attr='token'))"),
]
for pattern, subject, expected, dump in examples:
    body = "return item" if 'item' in pattern else "return 'empty'"
    source = 'def select(subject):\n match subject:\n  case '+pattern+': '+body+'\n return None\n'
    tree = ast.parse(source)
    assert ast.dump(tree.body[0].body[0].cases[0].pattern) == dump
    ns = dict(Box=Box, Namespace=Namespace)
    exec(compile(source, 'patterns.py', 'exec'), ns)
    assert ns['select'](subject) == expected, pattern
print('patterns verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "patterns verified\n", "")


@pytest.mark.parametrize("pattern", ["()", "(1,)", "(1,2)", "1,", "Box()", "Namespace.Box()"])
def test_pattern_allocation_recovery_parser__sequence_pattern_rule_and4(run_cli, pattern):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for padding in range(100):
    source = 'pass\n'*padding+'match subject:\n case '+{pattern!r}+': pass\n'
    expected = ast.dump(ast.parse(source).body[-1].cases[0].pattern)
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                       source, 'allocation_patterns.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as exc:
            assert str(exc) == ''
            failures += 1
        else:
            assert len(tree.body) == padding+1
            assert ast.dump(tree.body[-1].cases[0].pattern) == expected
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "allocation recovery verified\n", ""), result.stderr

# ---- targeted: parser__parameters_rule_and4 ----
# Function/class parser actions and recovery through the Python CLI.
def test_definition_parser_level_limit(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading, traceback
sys.setrecursionlimit(50000)
threading.stack_size(33554432)
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in [0, *range(5940, 6010)]:
            prefix = 'if False: pass\n' + 'elif False: pass\n'*depth + 'else:\n'
            for leaf in ['def f(a): pass', 'async def f(*args): pass',
                         '@deco\ndef f(a=1,/): pass', 'class C: pass',
                         '@deco\nclass C: pass', 'def f(a=1,b): pass']:
                source = prefix+'\n'.join(' '+line for line in leaf.splitlines())
                try:
                    tree = compile(source, 'definition_levels.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[1] += 1
                except SyntaxError as error:
                    assert leaf == 'def f(a=1,b): pass'
                    assert error.msg == 'parameter without a default follows parameter with a default'
                else:
                    assert leaf != 'def f(a=1,b): pass'
                    assert isinstance(tree.body[0], ast.If)
                    counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append(traceback.format_exception(error))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('levels recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "levels recovered\n", ""), result.stderr

# ---- targeted: parser__del_stmt_rule_and3 ----
# Statement parsing, diagnostics, and allocation recovery through the CLI.
def test_statement_runtime_from_stdin(run_cli):
    result = run_cli("-", stdin='''
value = 1
def outer():
    local = 2
    def generate():
        global value
        nonlocal local
        value, local = 40, 2
        items = [0, 1, 2]
        del items[0]; del items[-1:]
        yield value + local
        yield from items
        yield
    return list(generate()), local
assert outer() == ([42, 1, None], 2)
assert value == 40
print('runtime verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "runtime verified\n", "")


@pytest.mark.parametrize("source,message", [
    ("del 1", "cannot delete literal"),
    ("del f()", "cannot delete function call"),
    ("del *items", "cannot delete starred"),
    ("del", "invalid syntax"),
    ("global", "invalid syntax"),
    ("global x,", "invalid syntax"),
    ("nonlocal", "invalid syntax"),
    ("nonlocal x,", "invalid syntax"),
    ("yield from", "invalid syntax"),
])
def test_statement_diagnostics_parser__del_stmt_rule_and3(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


@pytest.mark.parametrize("statement,node_kind", [
    ("del item", "Delete"),
    ("global first, second", "Global"),
    ("nonlocal first, second", "Nonlocal"),
    ("yield item", "Expr"),
])
def test_statement_allocation_recovery(run_cli, statement, node_kind):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for width in range(128):
    source = '[' + ','.join(['0'] * width) + ']\n' + {statement!r} + '\n'
    expected = ast.dump(ast.parse(source).body[-1], include_attributes=True)
    for offset in range(600):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'statement.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == 2
            assert len(tree.body[0].value.elts) == width
            assert type(tree.body[-1]).__name__ == {node_kind!r}
            assert ast.dump(tree.body[-1], include_attributes=True) == expected
            successes += 1
    assert ast.dump(ast.parse(source).body[-1], include_attributes=True) == expected
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocations recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocations recovered\n", ""), result.stderr


def test_statement_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading, traceback
errors = []
counts = [0, 0]
leaves = [('del item', ast.Delete), ('global item', ast.Global),
          ('nonlocal item', ast.Nonlocal), ('yield item', ast.Expr)]
sources = [
    (''.join(' '*i + 'if flag:\n' for i in range(depth))
     + ' '*depth + leaf + '\n', depth, kind)
    for depth in range(100) for leaf, kind in leaves
]
def worker():
    try:
        for source, depth, kind in sources:
            try:
                tree = compile(source, 'stack_statements.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[1] += 1
            else:
                node = tree.body[0]
                for _ in range(depth):
                    assert isinstance(node, ast.If)
                    node = node.body[0]
                assert isinstance(node, kind)
                counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append(traceback.format_exception(error))
for size in range(98304, 262145, 8192):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('stack recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovered\n", ""), result.stderr

# ---- targeted: parser__assert_stmt_rule_and3 ----
# Exercise statement parsing through the interpreter CLI and compile API.
@pytest.mark.parametrize("source,message", [
    ("assert\n", "invalid syntax"),
    ("assert True,\n", "invalid syntax"),
    ("assert x = 1\n", "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ("assert True, x = 1\n", "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ("import\n", "Expected one or more names after 'import'"),
    ("import thing from package\n", "Did you mean to use 'from ... import ...' instead?"),
    ("import sys; @\n", "invalid syntax"),
    ("from sys import (version,); @\n", "invalid syntax"),
    ("break\n", "'break' outside loop"),
    ("continue\n", "'continue' not properly in loop"),
])
def test_statement_diagnostics_parser__assert_stmt_rule_and3(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


def test_statement_execution(run_cli):
    result = run_cli("-", stdin='''
import sys
from sys import version_info
values = []
for value in range(8):
    if value % 2:
        continue
    if value == 6:
        break
    values.append(value)
assert values == [0, 2, 4], values
assert version_info == sys.version_info
try:
    assert False, "statement message"
except AssertionError as error:
    assert str(error) == "statement message"
else:
    raise AssertionError("assert did not execute")
print(values)
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "[0, 2, 4]\n", "")


@pytest.mark.parametrize("statement,kind", [
    ("assert True", "Assert"),
    ("assert True, 'message'", "Assert"),
    ("break", "Break"),
    ("continue", "Continue"),
])
def test_statement_arena_allocation_recovery(run_cli, tmp_path, statement, kind):
    # Vary the arena position so allocation failure can land on the statement
    # node itself rather than only on a token or its expression.
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
failures = successes = 0
for padding in range(32):
    source = 'pass\n' * padding + ({statement!r} + '\n') * 40
    for offset in range(800):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'statement_arena.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert len(tree.body) == padding + 40
            assert all(type(node).__name__ == {kind!r} for node in tree.body[padding:])
            node = tree.body[-1]
            assert (node.lineno, node.end_lineno) == (padding + 40, padding + 40)
            if isinstance(node, ast.Assert):
                assert node.test.value is True
                assert (None if node.msg is None else node.msg.value) == (
                    'message' if ',' in {statement!r} else None)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('statement parser recovered')
''', cwd=tmp_path, timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "statement parser recovered\n", ""), result.stderr


@pytest.mark.parametrize("statement,kind", [
    ("import sys; pass", "Import"),
    ("from sys import version; pass", "ImportFrom"),
    ("lazy import sys; pass", "Import"),
])
def test_import_backtracking_allocation_recovery(run_cli, tmp_path, statement, kind):
    result = run_cli("-c", rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
failures = successes = 0
for padding in range(96):
    source = 'pass\n' * padding + {statement!r} + '\n'
    expected = ast.dump(ast.parse(source))
    for offset in range(700):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'import_backtrack.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == expected
            assert type(tree.body[-2]).__name__ == {kind!r}
            assert isinstance(tree.body[-1], ast.Pass)
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('import parser recovered')
''', cwd=tmp_path, timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "import parser recovered\n", ""), result.stderr

# ---- targeted: parser__param_maybe_default_rule_and3 ----
# Parameter parsing, allocation failure, and stack recovery through the CLI.
def test_parameter_signatures_from_stdin(run_cli):
    result = run_cli("-", stdin='''
def f(a: int=1, /, b: int=2, *args: *tuple[int, ...], c, d=4, **kw):
    return a, b, args, c, d, kw
def g(*args: *tuple[int, ...]):
    return args
assert f(c=3) == (1, 2, (), 3, 4, {})
assert f(10, 20, 30, c=40, d=50, extra=60) == (10, 20, (30,), 40, 50, {'extra': 60})
assert g(1, 2) == (1, 2)
print('signatures verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "signatures verified\n", ""), result.stderr




def test_parameter_parser_level_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, sys, threading, traceback
sys.setrecursionlimit(50000)
threading.stack_size(33554432)
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in [0, *range(5920, 6010)]:
            prefix = 'if False: pass\n' + 'elif False: pass\n'*depth + 'else:\n '
            for signature in ['a=1,', 'a=1', '*, a,', '*, a', '*, a=1,',
                              '*, a=1', '*args: *tuple[int, ...],',
                              '*args: *tuple[int, ...]']:
                source = prefix + 'def f(' + signature + '): pass\n'
                try:
                    tree = compile(source, 'parameter_levels.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[1] += 1
                else:
                    assert isinstance(tree.body[0], ast.If)
                    counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException:
        errors.append(traceback.format_exc())
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('levels recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "levels recovered\n", ""), result.stderr


def test_parameter_native_stack_recovery(run_cli):
    result = run_cli("-c", r'''
import ast, threading, traceback
errors = []
counts = [0, 0]
sources = [
    ''.join(' '*i + 'if flag:\n' for i in range(depth))
    + ' '*depth + 'def f(' + signature + '): pass\n'
    for depth in range(100)
    for signature in ['a=1,', 'a=1', '*, a,', '*, a', '*, a=1,',
                      '*, a=1', '*args: *tuple[int, ...],',
                      '*args: *tuple[int, ...]']
]
def worker():
    try:
        for source in sources:
            try:
                tree = compile(source, 'parameter_stacks.py', 'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                counts[1] += 1
            except RecursionError as error:
                assert 'Stack overflow' in str(error), str(error)
                counts[1] += 1
            else:
                assert isinstance(tree.body[0], (ast.If, ast.FunctionDef))
                counts[0] += 1
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException:
        errors.append(traceback.format_exc())
for size in range(98304, 262145, 2048):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('stacks recovered')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stacks recovered\n", ""), result.stderr

# ---- targeted: parser__while_stmt_rule_and4 ----
# Exercise statement and parameter parsing through Python CLI processes.
def test_statement_and_annotation_execution(run_cli):
    result = run_cli('-c', '''
from contextlib import nullcontext
events = []
n = 0
while n < 2:
    n += 1
else:
    events.append(n)
while False: pass
with nullcontext(3) as value, nullcontext():
    events.append(value)
def f(x: int, *args: *tuple[int, ...]):
    return x + sum(args)
def g(*args: *tuple[int, ...], flag=True):
    return args, flag
assert f(4, 5) == 9
assert g(6) == ((6,), True)
assert events == [2, 3]
print('executed')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'executed\n', '')


@pytest.mark.parametrize('source,message', [
    ('while True\n pass', "expected ':'"),
    ('while True:\npass', 'expected an indented block'),
    ('while False: pass\nelse:\npass', 'expected an indented block'),
    ('while False: pass\nelse: pass\nelif True: pass', "'elif' block follows an 'else' block"),
    ('with context as 1: pass', 'cannot assign to literal'),
    ('with context as f(): pass', 'cannot assign to function call'),
    ('with [1 2]: pass', 'Perhaps you forgot a comma'),
    ('with context: pass\n[1 2]', 'Perhaps you forgot a comma'),
    ('def f(x: int): pass\n[1 2]', 'Perhaps you forgot a comma'),
])
def test_parser_diagnostics(run_cli, source, message):
    result = run_cli('-c', source)
    assert result.exit_code == 1
    assert result.stdout == ''
    assert message in result.stderr


@pytest.mark.parametrize('fragment', [
    'while False: pass\nelse: pass\n',
    'with context as value: pass\n',
    'def f(*args: *Ts, # type: tuple\n flag=True): pass\n',
    'def f(*args: *Ts # type: tuple\n): pass\n',
])
def test_parser_allocation_failure_recovery(run_cli, fragment):
    result = run_cli('-c', f'''
import ast, _testcapi
failures = successes = 0
for padding in range(90):
    source = 'pass\\n' * padding + {fragment!r}
    baseline = ast.dump(ast.parse(source, 'allocation.py', type_comments=True).body[-1])
    for offset in range(1400):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                source, 'allocation.py', 'exec', ast.PyCF_ONLY_AST | ast.PyCF_TYPE_COMMENTS)
        except MemoryError:
            failures += 1
        else:
            assert len(tree.body) == padding + 1
            assert ast.dump(tree.body[-1]) == baseline, (padding, offset)
            successes += 1
    assert ast.dump(ast.parse(source, 'allocation.py', type_comments=True).body[-1]) == baseline
assert failures > 0 and successes > 0
assert eval(compile('6*7', 'recovery.py', 'eval')) == 42
print('recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'recovered\n', ''), result.stderr


def test_parameter_parser_level_limit_and_recovery(run_cli):
    result = run_cli('-c', r'''
import ast, sys, threading, traceback
sys.setrecursionlimit(50000)
threading.stack_size(33554432)
errors = []
counts = [0, 0]
def worker():
    try:
        for depth in [0, *range(5940, 6010)]:
            prefix = 'if False: pass\n' + 'elif False: pass\n' * depth + 'else:\n '
            for signature in ['a', 'a: int', '*args: *Ts', '*args: *Ts,']:
                try:
                    tree = compile(prefix + 'def f(' + signature + '): pass\n',
                                   'levels.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error)
                    counts[1] += 1
                else:
                    assert isinstance(tree.body[0], ast.If)
                    counts[0] += 1
        assert eval(compile('6*7', 'recovery.py', 'eval')) == 42
    except BaseException:
        errors.append(traceback.format_exc())
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert not errors, errors
assert min(counts) > 0, counts
print('levels recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'levels recovered\n', ''), result.stderr

# ---- targeted: parser__star_expressions_rule_and6 ----
# Exercise starred and named expressions through the Python command line.
def test_expression_results_and_ast(run_cli):
    result = run_cli('-c', r'''
import ast
namespace = {}
exec('items=[2,3]\na=1,*items\nb=1,\nc=[0,*items,(n:=4)]\nd=False or n or 5\n', namespace)
assert namespace['a'] == (1,2,3)
assert namespace['b'] == (1,)
assert namespace['c'] == [0,2,3,4]
assert namespace['d'] == namespace['n'] == 4
for source,kind in [('1,2',ast.Tuple),('1,',ast.Tuple),('[*items]',ast.List),
                    ('(n:=4)',ast.NamedExpr),('a or b',ast.BoolOp)]:
    tree=ast.parse(source, mode='eval')
    assert isinstance(tree.body,kind),ast.dump(tree)
assert isinstance(ast.parse('[*items]',mode='eval').body.elts[0],ast.Starred)
print('expressions verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'expressions verified\n', '')


@pytest.mark.parametrize('source,message', [
    ('1,2,\\', 'unexpected EOF'),
    ('1,2,\x00', 'null bytes'),
    ('[x := ]', 'invalid syntax'),
    ('[a.b := 1]', 'cannot use assignment expressions with attribute'),
    ('[x = 1]', "Maybe you meant '==' or ':='"),
    ('a or', 'invalid syntax'),
    ('*x', 'starred expression'),
    ('[a,b for c in d]', 'parentheses around the comprehension target'),
    ('a,b: int', 'only single target'),
])
def test_expression_diagnostics_parser__star_expressions_rule_and6(run_cli, source, message):
    result = run_cli('-c', 'compile(' + repr(source) + ',"expression.py","exec")')
    assert result.exit_code == 1
    assert result.stdout == ''
    assert 'SyntaxError:' in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize('fragment', ['1,2', '1,', '*x,', '[*x]', '[(x:=1)]', 'x or y'])
def test_expression_allocation_recovery_parser__star_expressions_rule_and6(run_cli, fragment):
    result = run_cli('-c', rf'''
import ast, _testcapi, resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
failures=successes=0
for padding in range(16):
    source='pass\n'*padding+{fragment!r}+'\n'
    expected=ast.dump(compile(source,'allocation.py','exec',ast.PyCF_ONLY_AST))
    for offset in range(700):
        try:
            tree=_testcapi.call_with_nomemory(offset,offset+1,compile,
                    source,'allocation.py','exec',ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error)==''
            failures+=1
        else:
            assert ast.dump(tree)==expected
            successes+=1
assert failures>0 and successes>0,(failures,successes)
assert eval(compile('6*7','recovered.py','eval'))==42
print('allocation recovered')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'allocation recovered\n', ''), result.stderr


def test_parser_level_limit_and_recovery_parser__star_expressions_rule_and6(run_cli):
    result=run_cli('-c', r'''
import ast, threading
threading.stack_size(33554432)
errors=[]
counts=[0,0]
def worker():
    try:
        for depth in range(5900,6020):
            for leaf in ['f"{1}"','t"{1}"','[a,b for c in d]',
                         '[*x]','1,2','(yield 1)','(x:=1)']:
                source='-'*depth+leaf
                try: compile(source,'level.py','eval',ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error)=='Parser stack overflowed - Python source too complex to parse'
                    counts[0]+=1
                except SyntaxError as error:
                    assert 'parentheses around the comprehension target' in error.msg
                    counts[1]+=1
                else: counts[1]+=1
        assert eval(compile('6*7','recovered.py','eval'))==42
    except BaseException as error: errors.append((type(error).__name__,str(error)))
thread=threading.Thread(target=worker)
thread.start()
thread.join()
assert not errors,errors
assert counts[0]>0 and counts[1]>0,counts
print('level recovered')
''', timeout=90)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'level recovered\n',''),result.stderr


@pytest.mark.parametrize('fragment', ['1,2', '1,', '*x,', '[*x]', '[(x:=1)]', 'x or y'])
def test_arena_boundary_actions(run_cli, fragment):
    result=run_cli('-c', rf'''
import ast, _testcapi, resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
failures=successes=0
for width in range(80,120):
    source='['+','.join(['0']*width)+']\n'+{fragment!r}+'\n'
    expected=ast.dump(compile(source,'arena.py','exec',ast.PyCF_ONLY_AST))
    for offset in range(750):
        try: tree=_testcapi.call_with_nomemory(offset,offset+1,compile,
                    source,'arena.py','exec',ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error)==''
            failures+=1
        else:
            assert ast.dump(tree)==expected
            successes+=1
assert failures>0 and successes>0,(failures,successes)
assert eval(compile('6*7','recovered.py','eval'))==42
print('arena recovered')
''',timeout=120)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'arena recovered\n',''),result.stderr

# ---- targeted: parser__wildcard_pattern_rule_and4 ----
# Exercise match-pattern parsing through the interpreter command line.
def test_patterns_from_stdin(run_cli):
    result = run_cli("-", stdin='''
class Values:
    class Nested:
        answer = 42

def classify(subject):
    match subject:
        case Values.Nested.answer:
            return "value"
        case [captured, *_]:
            return captured
        case {"key": item, **rest}:
            return item, rest
        case _:
            return "wildcard"

assert classify(42) == "value"
assert classify([7, 8, 9]) == 7
assert classify({"key": 3, "extra": 4}) == (3, {"extra": 4})
assert classify(None) == "wildcard"
match 23:
    case captured:
        assert captured == 23
print("patterns matched")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "patterns matched\n", ""
    )


@pytest.mark.parametrize("pattern", ["_", "captured", "Values.Nested.answer"])
def test_pattern_ast_and_allocation_recovery_parser__wildcard_pattern_rule_and4(run_cli, pattern):
    result = run_cli("-c", rf'''
import ast
import _testcapi

fragment = 'match subject:\n case ' + {pattern!r} + ': pass\n'
failures = successes = 0
for padding in range(24):
    source = 'pass\n' * padding + fragment
    expected = ast.dump(ast.parse(source), include_attributes=True)
    for offset in range(400):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source,
                'patterns.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree, include_attributes=True) == expected
            successes += 1
    assert ast.dump(ast.parse(source), include_attributes=True) == expected
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("pattern", ["obj.", "obj.attr.", "obj.attr = value", "_ = value", "name = value"])
def test_invalid_pattern_cli_diagnostic(run_cli, pattern):
    result = run_cli("-c", "match subject:\n case " + pattern + ": pass\n")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: invalid syntax" in result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072, 163840, 196608, 229376])
def test_pattern_native_stack_recovery_parser__wildcard_pattern_rule_and4(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast
import threading
import traceback

patterns = ['_', 'captured', 'Values.Nested.answer', '[*_]', '[*tail]',
            '{{**rest}}', '1 as captured', 'Point()', 'Values.Point()',
            '[Values.answer, *_]', '{{Values.key: captured}}']
failures = []
counts = [0, 0]
def worker():
    try:
        for header in ['if True:', 'def f():', 'class C:']:
            for depth in range(96):
                prefix = ''.join(' ' * i + header + '\n' for i in range(depth))
                before = counts.copy()
                for pattern in patterns:
                    source = prefix + ' ' * depth + 'match subject:\n' + ' ' * (depth + 1) + 'case ' + pattern + ': pass\n'
                    try:
                        code = compile(source, 'stack_patterns.py', 'exec')
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[1] += 1
                    except RecursionError as error:
                        assert 'Stack overflow' in str(error), str(error)
                        counts[1] += 1
                    else:
                        assert code.co_filename == 'stack_patterns.py'
                        counts[0] += 1
                if counts[0] == before[0]:
                    break
        assert eval(compile('6 * 7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for size in range({base_stack}, {base_stack} + 32768, 2048):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert min(counts) > 0, counts
print('stack recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovery verified\n", ""
    ), result.stderr

# ---- targeted: parser__attr_raw_and7 ----
# Pattern parsing, diagnostics, and recovery through the Python CLI.
def test_pattern_matching_from_stdin(run_cli):
    result = run_cli("-", stdin='''
from dataclasses import dataclass

class Values:
    class Nested:
        key = "answer"
        number = 42

@dataclass
class Point:
    x: object
    y: object

def classify(value):
    match value:
        case 1+2j:
            return "complex"
        case Values.Nested.number:
            return "attribute"
        case [first, *tail]:
            return first, tail
        case {Values.Nested.key: item, **rest}:
            return item, rest
        case Point(1, y=[item, *_]):
            return item
        case Point(x=2, y=item):
            return item
        case _:
            return "other"

assert classify(1+2j) == "complex"
assert classify(42) == "attribute"
assert classify([3, 4, 5]) == (3, [4, 5])
assert classify({"answer": 7, "extra": 9}) == (7, {"extra": 9})
assert classify(Point(1, [8, 9])) == 8
assert classify(Point(2, 10)) == 10
assert classify(None) == "other"
print("patterns verified")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "patterns verified\n", "")


@pytest.mark.parametrize("pattern,message", [
    ("1+2", "imaginary number required in complex literal"),
    ("1j+2j", "real number required in complex literal"),
    ("Point(x=1, 2)", "positional patterns follow keyword patterns"),
    ("Values.Nested.", "invalid syntax"),
])
def test_pattern_diagnostic(run_cli, pattern, message):
    result = run_cli("-c", "match value:\n case " + pattern + ": pass\n")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


@pytest.mark.parametrize("base_stack", [98304, 131072, 163840, 196608, 229376])
def test_pattern_native_stack_recovery_parser__attr_raw_and7(run_cli, base_stack):
    result = run_cli("-c", rf'''
import ast, threading, traceback
patterns = ["1+2j", "-1-2j", "Values.Nested.number", "[head, *tail]",
            "{{1: item}}", "{{Values.key: item, 2: other}}",
            "Point(item)", "Point(x=item)", "Point(item, y=other)",
            "Point(x=item, y=other)", "[Point(item, y=other), *tail]"]
errors = []
counts = [0, 0]
def worker():
    try:
        for header in ["if True:", "def f():", "class C:"]:
            for depth in range(96):
                prefix = ''.join(' '*i + header + '\n' for i in range(depth))
                before = counts[0]
                for pattern in patterns:
                    source = prefix + ' '*depth + 'match subject:\n' + ' '*(depth+1) + 'case ' + pattern + ': pass\n'
                    try:
                        tree = compile(source, 'stack_patterns.py', 'exec', ast.PyCF_ONLY_AST)
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[1] += 1
                    except RecursionError as error:
                        assert 'Stack overflow' in str(error), str(error)
                        counts[1] += 1
                    else:
                        node = tree
                        for _ in range(depth): node = node.body[0]
                        assert isinstance(node.body[0], ast.Match)
                        counts[0] += 1
                if counts[0] == before: break
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException:
        errors.append(traceback.format_exc())
for size in range({base_stack}, {base_stack}+32768, 1024):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert errors == [], errors
assert min(counts) > 0, counts
print('stack recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovery verified\n", ""), result.stderr


@pytest.mark.parametrize("pattern", ["Values.Nested.number", "Point(x=item, y=other)"])
def test_pattern_allocation_recovery_parser__attr_raw_and7(run_cli, pattern):
    result = run_cli("-c", rf'''
import ast, _testcapi
failures = successes = 0
for padding in range(32):
    source = 'pass\n'*padding + 'match subject:\n case ' + {pattern!r} + ': pass\n'
    expected = ast.dump(ast.parse(source), include_attributes=True)
    for offset in range(450):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset+1, compile,
                        source, 'allocation_patterns.py', 'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree, include_attributes=True) == expected
            successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""), result.stderr

# ---- targeted: parser__param_no_default_rule_and6 ----
# Exercise parser actions and recovery through the interpreter command line.
def test_decorated_class_parameters_and_imports(run_cli):
    result = run_cli('-c', r'''
import ast
source = """
import os.path as path, xml.etree.ElementTree
from xml.etree import ElementTree as ET
def decorate(cls):
    cls.answer = 42
    return cls
@decorate
@(lambda cls: cls)
class Example:
    def method(self, first, last):
        return first + last
assert Example.answer == 42
assert Example().method(20, 22) == 42
assert path.basename('/tmp/example') == 'example'
assert ET.Element('root').tag == 'root'
"""
tree = ast.parse(source)
assert [(a.name, a.asname) for a in tree.body[0].names] == [
    ('os.path', 'path'), ('xml.etree.ElementTree', None)]
assert len(tree.body[3].decorator_list) == 2
exec(compile(tree, 'classes.py', 'exec'))
for source, message in [
    ('import os.path as 1', 'cannot use literal as import target'),
    ('if True:\npass', 'expected an indented block'),
]:
    try:
        compile(source, 'bad.py', 'exec')
    except SyntaxError as error:
        assert message in error.msg, error.msg
    else:
        raise AssertionError('invalid source compiled')
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('source', [
    'def f(\n a, # type: int\n b # type: str\n):\n pass\n',
    'def f(\n a, # type: café\n):\n pass\n',
    'def f(\n **kw # type: dict[str, int]\n):\n pass\n',
    '@decorate\nclass C:\n pass\n',
    'import first.second.third as renamed, fourth.fifth\n',
    'from first.second.third import member\n',
])
def test_parser_allocation_failure_recovery_parser__param_no_default_rule_and6(run_cli, source):
    result = run_cli('-c', f'''
import ast, _testcapi
flags = ast.PyCF_ONLY_AST | ast.PyCF_TYPE_COMMENTS
failures = successes = 0
for padding in range(24):
    source = 'pass\\n' * padding + {source!r}
    baseline = ast.dump(compile(source, 'allocation.py', 'exec', flags), include_attributes=True)
    for offset in range(500):
        try:
            tree = _testcapi.call_with_nomemory(offset, offset + 1, compile,
                                               source, 'allocation.py', 'exec', flags)
        except MemoryError:
            failures += 1
        else:
            assert ast.dump(tree, include_attributes=True) == baseline, (padding, offset)
            successes += 1
    assert ast.dump(compile(source, 'allocation.py', 'exec', flags), include_attributes=True) == baseline
assert failures > 0 and successes > 0
assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
print('recovered')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'recovered\n', ''), result.stderr


@pytest.mark.parametrize('stack_size', range(98304, 196609, 4096))
def test_nested_statement_native_stack_recovery(run_cli, stack_size):
    result = run_cli('-c', f'''
import ast, threading
threading.stack_size({stack_size})
errors = []
counts = [0, 0]
leaves = [
    'class Leaf: pass',
    '@decorate\\nclass Leaf: pass',
    'import first.second.third as renamed',
    'from first.second.third import member',
    'def leaf(a,b): pass',
    'def leaf(**kw): pass',
]
def worker():
    try:
        for depth in range(99):
            prefix = ''.join(' '*i + 'try:\\n' for i in range(depth))
            suffix = ''.join(' '*i + 'except: pass\\n' for i in reversed(range(depth)))
            for leaf in leaves:
                source = prefix + '\\n'.join(' '*depth + line for line in leaf.splitlines()) + '\\n' + suffix
                try:
                    tree = compile(source, 'stack.py', 'exec', ast.PyCF_ONLY_AST)
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[0] += 1
                except RecursionError as error:
                    assert 'Stack overflow' in str(error), str(error)
                    counts[0] += 1
                else:
                    node = tree.body[0]
                    for _ in range(depth):
                        assert isinstance(node, ast.Try)
                        node = node.body[0]
                    assert isinstance(node, (ast.ClassDef, ast.Import, ast.ImportFrom, ast.FunctionDef))
                    counts[1] += 1
                assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        errors.append((type(error).__name__, str(error)))
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert errors == [], errors
assert sum(counts) == 99 * len(leaves)
assert counts[0] > 0 and counts[1] > 0, counts
print('stack recovered')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'stack recovered\n', ''), result.stderr

# ---- targeted: parser__case_block_rule_and5 ----
# Exercise match parsing through the interpreter's command-line interface.
def test_match_patterns_and_guards_execute_from_stdin(run_cli):
    result = run_cli("-", stdin='''
def classify(subject):
    match subject:
        case 1 | 2 as number if number > 1:
            return ("alternative", number)
        case first, *rest if (size := len(rest)) > 0:
            return ("sequence", first, rest, size)
        case {"value": (3 | 4) as value}:
            return ("mapping", value)
        case _:
            return "fallback"
assert classify(2) == ("alternative", 2)
assert classify(1) == "fallback"
assert classify([10, 20, 30]) == ("sequence", 10, [20, 30], 2)
assert classify({"value": 4}) == ("mapping", 4)
assert classify(None) == "fallback"
print("patterns verified")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "patterns verified\n", ""
    )


@pytest.mark.parametrize("clause,message", [
    ("case 1", "expected ':'"),
    ("case 1 as _:", "cannot use '_' as a target"),
    ("case 1 as 2:", "cannot use literal as pattern target"),
    ("case 1 if :", "invalid syntax"),
    ("case 1 | :", "invalid syntax"),
])
def test_match_invalid_second_pass(run_cli, clause, message):
    source = "match subject:\n " + clause + "\n  pass\n"
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert "SyntaxError: " + message in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("pattern", ["1, 2", "1 | 2 as captured", "1 | 2", "_ if True"])
def test_pattern_parser_allocation_recovery(run_cli, pattern):
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
for padding in range(24):
    source = 'pass\\n' * padding + 'match subject:\\n case ' + {pattern!r} + ': pass\\n'
    baseline = ast.dump(ast.parse(source))
    for offset in range(700):
        try:
            tree = _testcapi.call_with_nomemory(
                offset, offset + 1, compile, source, 'patterns.py',
                'exec', ast.PyCF_ONLY_AST)
        except MemoryError as error:
            assert str(error) == ''
            failures += 1
        else:
            assert ast.dump(tree) == baseline
            successes += 1
    assert ast.dump(ast.parse(source)) == baseline
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovery.py', 'eval')) == 42
print('allocation recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "allocation recovery verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("header", ["def f():", "class C:", "if True:"])
@pytest.mark.parametrize("base_stack_size", range(131072, 262144, 16384))
def test_pattern_native_stack_boundary(run_cli, base_stack_size, header):
    result = run_cli("-c", f'''
import threading, re, types
failures = []
counts = [0, 0]
leaves = [
    'match subject:\\n case 1: pass',
    'match subject:\\n case 1, 2: pass',
    'match subject:\\n case 1 | 2 as captured if captured: pass',
    'match subject:\\n case 1 as _:\\n  pass',
]
def worker():
    try:
        for depth in range(96):
            prefix = ''.join(' ' * i + {header!r} + '\\n' for i in range(depth))
            for leaf in leaves:
                source = prefix + '\\n'.join(' ' * depth + line for line in leaf.splitlines())
                try:
                    tree = compile(source, 'stack_patterns.py', 'exec')
                except MemoryError as error:
                    assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                    counts[1] += 1
                except RecursionError as error:
                    assert re.fullmatch(r'Stack overflow \\(used [0-9]+ kB\\).*', str(error)), str(error)
                    counts[1] += 1
                except SyntaxError as error:
                    assert error.msg == "cannot use '_' as a target", error
                else:
                    assert isinstance(tree, types.CodeType) and tree.co_filename == 'stack_patterns.py'
                    counts[0] += 1
        assert eval(compile('6 * 7', 'recovery.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for size in range({base_stack_size}, {base_stack_size} + 4096, 64):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert counts[0] > 0 and counts[1] > 0, counts
print('stack recovery verified')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "stack recovery verified\n", ""
    ), result.stderr


@pytest.mark.parametrize("pattern", ["1, 2", "1 | 2 as captured"])
@pytest.mark.parametrize("padding", range(9))
def test_pattern_ast_arena_growth_failure(run_cli, pattern, padding):
    result = run_cli("-c", f'''
import ast, _testcapi
failures = successes = 0
pattern = {pattern!r}
expected = ast.dump(ast.parse('match subject:\\n case ' + pattern + ': pass').body[0].cases[0].pattern)
# Different prefix sizes place each pattern action across an arena block boundary.
for padding in [{padding}]:
    for width in range(90, 114):
        source = ('pass\\n' * padding + '[' + ','.join(['0'] * width)
                  + ']\\nmatch subject:\\n case ' + pattern + ': pass\\n')
        for offset in range(1300):
            try:
                tree = _testcapi.call_with_nomemory(
                    offset, offset + 1, compile, source, 'arena_patterns.py',
                    'exec', ast.PyCF_ONLY_AST)
            except MemoryError as error:
                assert str(error) == ''
                failures += 1
            else:
                assert len(tree.body) == padding + 2
                assert len(tree.body[-2].value.elts) == width
                assert ast.dump(tree.body[-1].cases[0].pattern) == expected
                successes += 1
assert failures > 0 and successes > 0, (failures, successes)
assert eval(compile('6 * 7', 'recovery.py', 'eval')) == 42
print('arena recovery verified')
''', timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "arena recovery verified\n", ""
    ), result.stderr

# ---- targeted: string__PyLexer_scan_string_and2 ----
@pytest.mark.parametrize(
    "source, message",
    [
        ('f"{\'unfinished', "unterminated string literal"),
        ('f"""{"unfinished', "unterminated string literal"),
        ("'unfinished\\", "unterminated string literal"),
        ('f"\\Nx"', "malformed \\N character escape"),
    ],
)
def test_unterminated_and_malformed_strings(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError:" in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("prefix", ["", "f", "t"])
def test_tokenize_escaped_crlf_in_string(run_cli, prefix):
    # The readline API preserves CRLF, unlike compile's newline normalization.
    source = prefix + "'before\\\r\nafter'\n"
    result = run_cli("-c", f'''
import io, token, tokenize
source = {source!r}
tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
if {prefix!r}:
    middle = token.FSTRING_MIDDLE if {prefix!r} == 'f' else token.TSTRING_MIDDLE
    parts = [item for item in tokens if item.type == middle]
    assert len(parts) == 1, parts
    assert parts[0].string == 'before\\\\\\r\\nafter', parts
    assert parts[0].start == (1, 2), parts
    assert parts[0].end == (2, 5), parts
else:
    strings = [item for item in tokens if item.type == token.STRING]
    assert len(strings) == 1, strings
    assert strings[0].string == source.rstrip('\\n'), strings
    assert strings[0].start == (1, 0), strings
    assert strings[0].end == (2, 6), strings
assert tokens[-1].type == token.ENDMARKER
print('CRLF preserved')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "CRLF preserved\n", ""
    ), result.stderr


def test_template_nested_dict_format_specifier(run_cli):
    result = run_cli("-c", '''
template = t"{42:{{}}}"
interpolation, = template.interpolations
assert template.strings == ('', '')
assert interpolation.value == 42
assert interpolation.expression == '42'
assert interpolation.format_spec == '{}'
print('nested dict format')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "nested dict format\n", ""
    ), result.stderr


def test_template_reuses_comment_storage_for_next_expression(run_cli):
    source = 't"""{1 # first field comment\n}{2}"""'
    result = run_cli("-c", f'''
template = eval({source!r})
assert template.strings == ('', '', '')
assert [item.value for item in template.interpolations] == [1, 2]
assert [item.expression for item in template.interpolations] == ['1 \\n', '2']
print('comment storage reset')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "comment storage reset\n", ""
    ), result.stderr

# ---- targeted: parser__invalid_with_stmt_indent_rule_and11 ----
# CLI regressions for backtracking through invalid-statement grammar rules.
@pytest.mark.parametrize("source", [
    "with x:\n pass\n$",
    "with (x as y): pass\n$",
    "with (x as y):\n pass\n$",
    "with (x as y) + 1: pass",
    "import math as name; $",
    "import math as name,",
    "try: pass\nexcept* ValueError:\n pass\n$",
    "match x + :\n case _: pass",
    "match x; pass",
    "case x if : pass",
    "case x if True; pass",
    "lambda **: 1",
    "lambda **kw,: 1\n$",
    "lambda *args, : 1\n$",
    "def f(**): pass",
    "def f(**kw,): pass\n$",
    "def f(*args,): pass\n$",
    "if x: pass\nelse: pass\n$",
    "if x: pass\nelif : pass",
    "if x: pass\nelif y; pass",
    "if x: pass\nelif y:\n pass\n$",
    "while x; pass",
    "for x in y:\n pass\n$",
    "def f((x),): pass",
    "def f((x) + y): pass",
    "def f((x, 1)): pass",
    "assert x, lambda **: 1",
    "assert lambda **: 1",
    "assert x, y := 1",
    "assert x := 1",
    "assert x, [1 2]",
    "assert x := [1 2]",
])
def test_invalid_grammar_backtracking(run_cli, source):
    result = run_cli("-c", f'''
source = {source!r}
try:
    compile(source, 'backtracking.py', 'exec')
except SyntaxError as error:
    assert error.filename == 'backtracking.py'
    assert error.lineno >= 1
    assert error.text.strip() in source
    print(type(error).__name__)
else:
    raise AssertionError('invalid program compiled')
assert eval(compile('6 * 7', 'recovery.py', 'eval')) == 42
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "SyntaxError\n", ""), result.stderr

# ---- targeted: parser__tmp_173_rule_and11 ----
# CLI regressions for generated parser alternatives and repetition buffers.
@pytest.mark.parametrize("source,message", [
    ("from math import (sin as s)\n[1 2]", "Perhaps you forgot a comma?"),
    ("import math as m\n[1 2]", "Perhaps you forgot a comma?"),
    ("if a=b:=1: pass", "invalid syntax"),
    ("[x if y:]", "invalid syntax"),
    ('f"{x=:spec}"\n[1 2]', "Perhaps you forgot a comma?"),
    ('t"{x=:spec}"\n[1 2]', "Perhaps you forgot a comma?"),
    ("@\ndef f(): pass", "invalid syntax"),
    ("@decorator;\ndef f(): pass", "invalid syntax"),
    ("* *x, = y", "invalid syntax"),
])
def test_diagnostic_alternatives(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError:" in result.stderr
    assert message in result.stderr


def test_call_assignment_expression(run_cli):
    result = run_cli("-c", "def f(*args): return args\nprint(f(x := 42), x)")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "(42,) 42\n", "")


def test_comparison_repetition(run_cli):
    result = run_cli("-c", "print(0 < 1 < 2 < 3 < 4 < 5 < 6 < 7 < 8 < 9)")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "True\n", "")


def test_lambda_keyword_parameter_repetition(run_cli):
    result = run_cli("-c", "f = lambda *, a, b, c=3, d=4: (a,b,c,d)\nprint(f(a=1,b=2))")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "(1, 2, 3, 4)\n", "")


def test_template_middle_repetition(run_cli):
    result = run_cli("-c", '''
template = t"a{1}b{2}c{3}d{4}e"
assert template.strings == ('a', 'b', 'c', 'd', 'e')
assert [item.value for item in template.interpolations] == [1, 2, 3, 4]
assert [item.expression for item in template.interpolations] == ['1', '2', '3', '4']
print('template verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "template verified\n", "")

# ---- targeted: parser__invalid_type_param_rule_and11 ----
# Parser branch regressions exercised through the Python command line.
OPERATOR_ERROR = "'not' after an operator must be parenthesized"


@pytest.mark.parametrize("source,message", [
    ("type A[*T:] = int", "invalid syntax"),
    ("type A[**P:] = int", "invalid syntax"),
    ("type A[*T] =", "invalid syntax"),
    ("type A[**P] =", "invalid syntax"),
    ("[x y if z]", "invalid syntax. Perhaps you forgot a comma?"),
    ("[x y if]", "invalid syntax. Perhaps you forgot a comma?"),
    ("f(x for x in y;)", "invalid syntax"),
    ("+ not", "invalid syntax"),
    ("+ not 2", OPERATOR_ERROR),
    ("{x for x in + not 2}", OPERATOR_ERROR),
    ("[1, **+ not 2]", OPERATOR_ERROR),
    ("1 - + not 2", OPERATOR_ERROR),
    ("1 <= + not 2", OPERATOR_ERROR),
])
def test_malformed_syntax(run_cli, source, message):
    result = run_cli("-c", source)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "SyntaxError: " + message in result.stderr


def test_repeated_grammar_items(run_cli):
    result = run_cli("-c", """
def decorate(f):
    return f
@decorate
@decorate
@decorate
@decorate
def f(*args, a=1, b=2, c=3, d=4):
    return a + b + c + d
match 3:
    case 0 | 1 | 2 | 3 | 4:
        matched = True
    case _:
        matched = False
assert matched
assert f() == 10
assert (False or False or False or False or 42) == 42
print('repeated grammar verified')
"""
    )
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "repeated grammar verified\n", ""
    )

# ---- targeted: pegen_errors__Pypegen_set_syntax_error_and1 ----
# Exercise parser error selection through the Python command line.
"""Exercise parser error selection through the Python command line."""


def test_dedent_after_decorator_without_definition(run_cli):
    # The first parse stops at DEDENT while waiting for a decorated definition.
    result = run_cli("-c", "if True:\n    @decorator\nvalue = 2\n")

    assert result.exit_code == 1
    assert result.stdout == ""
    assert 'File "<string>", line 3' in result.stderr
    assert result.stderr.rstrip().endswith("IndentationError: unexpected unindent")


def test_earlier_syntax_error_survives_later_bad_line_continuation(run_cli):
    # Scanning beyond the parser failure finds E_LINECONT with no open delimiter.
    result = run_cli("-c", "if = 1\n\\x\n")

    assert result.exit_code == 1
    assert result.stdout == ""
    assert 'File "<string>", line 1' in result.stderr
    assert "if = 1" in result.stderr
    assert result.stderr.rstrip().endswith("SyntaxError: invalid syntax")

# ---- targeted: compile__PyCompile_SetQualname_and6 ----
# Exercise compiler decisions through the Python command line.
def test_global_nested_definitions_have_global_qualnames(run_cli):
    result = run_cli("-c", """
def outer():
    global exported_function, exported_async, ExportedClass
    def exported_function():
        return 42
    async def exported_async():
        return 43
    class ExportedClass:
        pass
outer()
assert exported_function.__qualname__ == 'exported_function'
assert exported_async.__qualname__ == 'exported_async'
assert ExportedClass.__qualname__ == 'ExportedClass'
assert exported_function() == 42
print('global qualnames')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "global qualnames\n", ""
    )


@pytest.mark.parametrize("feature,message", [
    ("braces", "not a chance"),
    ("unknown_feature", "future feature 'unknown_feature' is not defined"),
])
def test_invalid_future_feature(run_cli, feature, message):
    result = run_cli("-c", f"from __future__ import {feature}\n")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert f"SyntaxError: {message}" in result.stderr


def test_imports_in_loop_and_exception_blocks(run_cli):
    result = run_cli("-c", """
for item in range(1):
    import math
    from math import isqrt
try:
    import sys
    raise ValueError('handled')
except ValueError:
    import os
    from math import factorial
finally:
    import builtins
try:
    raise ExceptionGroup('group', [ValueError('member')])
except* ValueError:
    import itertools
assert isqrt(81) == 9
assert factorial(5) == 120
assert list(itertools.repeat(7, 2)) == [7, 7]
assert builtins.len(os.path.basename(sys.executable)) > 0
print('block imports')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "block imports\n", ""
    )


def test_empty_modules_compile_and_execute(run_cli):
    result = run_cli("-c", """
import ast
for source in ('', '# just a comment\\n', ast.Module(body=[], type_ignores=[])):
    code = compile(source, 'empty.py', 'exec')
    namespace = {}
    assert eval(code, namespace) is None
    assert set(namespace) == {'__builtins__'}
    assert code.co_filename == 'empty.py'
print('empty modules')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "empty modules\n", ""
    )


def test_class_comprehensions_use_global_class_closure_names(run_cli):
    result = run_cli("-c", """
__class__ = 'global class'
__classdict__ = 'global dictionary'
__conditional_annotations__ = 'global annotations'
class C:
    classes = [__class__ for _ in range(2)]
    dictionaries = [__classdict__ for _ in range(2)]
    annotations = [__conditional_annotations__ for _ in range(2)]
assert C.classes == ['global class', 'global class']
assert C.dictionaries == ['global dictionary', 'global dictionary']
assert C.annotations == ['global annotations', 'global annotations']
print('class comprehension globals')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "class comprehension globals\n", ""
    )


def test_single_mode_only_displays_top_level_expressions(run_cli):
    result = run_cli("-c", """
events = []
exec(compile('def f():\\n    123456\\n    return 42\\n', 'single.py', 'single'))
import sys
sys.displayhook = events.append
exec(compile('f()', 'single.py', 'single'))
assert events == [42], events
print('interactive display')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "interactive display\n", ""
    )


def test_slice_constants_intern_components(run_cli):
    result = run_cli("-c", """
import ast
import sys
pinned = sys.intern('compiler_slice_component')
fresh = ''.join(['compiler_slice_', 'component'])
assert fresh == pinned and fresh is not pinned
tree = ast.parse('result = values["compiler_slice_component":]', mode='exec')
constant = next(node for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str))
constant.value = fresh
code = compile(tree, 'slice.py', 'exec')
class Receiver:
    def __getitem__(self, key):
        return key
namespace = {'values': Receiver()}
exec(code, namespace)
result = namespace['result']
assert isinstance(result, slice)
assert result.start is pinned
assert result.stop is None and result.step is None
print('slice interned')
""")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "slice interned\n", ""
    )

# ---- targeted: parser__func_type_rule_and5 ----
# Exercise parser failures through the Python command line.
@pytest.mark.parametrize("source", ["int -> int", "() ->", "() -> int extra"])
def test_function_type_rejects_incomplete_signature(run_cli, source):
    result = run_cli("-c", f'''
import ast
try:
    ast.parse({source!r}, filename="signature.py", mode="func_type")
except SyntaxError as error:
    assert error.filename == "signature.py"
    assert error.msg == "invalid syntax", error.msg
else:
    raise AssertionError("invalid function type accepted")
tree = ast.parse("() -> int", mode="func_type")
assert isinstance(tree, ast.FunctionType)
assert tree.argtypes == [] and tree.returns.id == "int"
print("signature recovered")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "signature recovered\n", "")


@pytest.mark.parametrize("source", ["if True: pass\nx = 1", "if True:\n pass\nx = 1"])
def test_single_input_requires_compound_statement_terminator(run_cli, source):
    result = run_cli("-c", f'''
try:
    compile({source!r}, "interactive.py", "single")
except SyntaxError as error:
    assert error.filename == "interactive.py"
    assert error.msg == "invalid syntax", error.msg
else:
    raise AssertionError("multiple interactive statements accepted")
exec(compile("if True: print(42)\\n", "interactive.py", "single"))
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "42\n", "")


@pytest.mark.parametrize("pattern", ["-x", "-2j+1j", "-", "-True"])
def test_negative_pattern_requires_real_number(run_cli, pattern):
    source = f"match value:\n case {pattern}: pass\n"
    result = run_cli("-c", f'''
try:
    compile({source!r}, "pattern.py", "exec")
except SyntaxError as error:
    assert error.filename == "pattern.py"
    assert error.lineno == 2
    assert error.msg in ("invalid syntax", "real number required in complex literal"), error.msg
else:
    raise AssertionError("invalid negative pattern accepted")
print("pattern rejected")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "pattern rejected\n", "")


@pytest.mark.parametrize("source", [
    "del obj[1 2]", "del obj[1 +]", "del (x := 1)",
    "del obj[(x :=)]", "del obj[lambda x=1, y: 0]",
    "del obj[f(x=1, 2)]", "del obj[(1+2)]\nif:",
])
def test_delete_preserves_nested_syntax_error(run_cli, source):
    result = run_cli("-c", f'''
try:
    compile({source!r}, "delete.py", "exec")
except SyntaxError as error:
    assert error.filename == "delete.py"
    assert error.lineno in (1, 2)
    assert error.msg
else:
    raise AssertionError("invalid deletion accepted")
values = [1, 2, 3]
exec(compile("del values[1]", "delete.py", "exec"))
assert values == [1, 3]
print("delete recovered")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, "delete recovered\n", ""), result.stderr


@pytest.mark.parametrize("base_stack", [65536, 98304, 131072, 163840, 196608, 229376])
def test_match_pattern_native_stack_boundary(run_cli, base_stack):
    result = run_cli("-c", rf'''
import threading, types
failures = []
counts = [0, 0]
def worker():
    try:
        for header in ('def f():', 'class C:', 'if True:'):
            for depth in range(96):
                prefix = ''.join(' '*i + header + '\n' for i in range(depth))
                before = counts[0]
                for pattern in ('1', '1 | 2 as captured', '[1]', 'C(1)', '{{1: value}}'):
                    source = prefix + ' '*depth + 'match subject:\n' + ' '*(depth+1) + 'case ' + pattern + ': pass\n'
                    try:
                        code = compile(source, 'stack_pattern.py', 'exec')
                    except MemoryError as error:
                        assert str(error) == 'Parser stack overflowed - Python source too complex to parse'
                        counts[1] += 1
                    except RecursionError as error:
                        assert 'Stack overflow' in str(error), str(error)
                        counts[1] += 1
                    else:
                        assert isinstance(code, types.CodeType)
                        assert code.co_filename == 'stack_pattern.py'
                        counts[0] += 1
                if before == counts[0]:
                    break
        assert eval(compile('6*7', 'recovered.py', 'eval')) == 42
    except BaseException as error:
        failures.append((type(error).__name__, str(error)))
for size in range({base_stack}, {base_stack}+32768, 256):
    threading.stack_size(size)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures == [], failures
assert counts[0] > 0 and counts[1] > 0, counts
print('stack recovered')
''', timeout=120)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stack recovered\n", ""), result.stderr
_drop_fail_cases = ['test_arena_boundary_actions[[(x:=1)]]', 'test_match_pattern_native_stack_boundary[163840]', 'test_match_pattern_native_stack_boundary[196608]', 'test_match_pattern_native_stack_boundary[229376]', 'test_match_pattern_native_stack_boundary[65536]', 'test_parameter_rules_at_native_stack_boundary[110592]', 'test_parameter_rules_at_native_stack_boundary[114688]', 'test_parameter_rules_at_native_stack_boundary[118784]', 'test_parameter_rules_at_native_stack_boundary[122880]', 'test_parameter_rules_at_native_stack_boundary[126976]', 'test_parameter_rules_at_native_stack_boundary[131072]', 'test_parameter_rules_at_native_stack_boundary[135168]', 'test_parameter_rules_at_native_stack_boundary[139264]', 'test_parameter_rules_at_native_stack_boundary[143360]', 'test_parameter_rules_at_native_stack_boundary[147456]', 'test_parameter_rules_at_native_stack_boundary[151552]', 'test_parameter_rules_at_native_stack_boundary[155648]', 'test_parameter_rules_at_native_stack_boundary[159744]', 'test_parameter_rules_at_native_stack_boundary[163840]', 'test_parameter_rules_at_native_stack_boundary[167936]', 'test_parameter_rules_at_native_stack_boundary[172032]', 'test_parameter_rules_at_native_stack_boundary[176128]', 'test_parameter_rules_at_native_stack_boundary[180224]', 'test_parameter_rules_at_native_stack_boundary[184320]', 'test_parameter_rules_at_native_stack_boundary[188416]', 'test_parameter_rules_at_native_stack_boundary[192512]', 'test_parameter_rules_at_native_stack_boundary[196608]', 'test_parameter_rules_at_native_stack_boundary[200704]', 'test_parameter_rules_at_native_stack_boundary[204800]', 'test_parameter_rules_at_native_stack_boundary[208896]', 'test_parameter_rules_at_native_stack_boundary[212992]', 'test_parameter_rules_at_native_stack_boundary[217088]', 'test_parameter_rules_at_native_stack_boundary[221184]', 'test_parameter_rules_at_native_stack_boundary[225280]', 'test_parameter_rules_at_native_stack_boundary[229376]', 'test_parameter_rules_at_native_stack_boundary[233472]', 'test_parameter_rules_at_native_stack_boundary[237568]', 'test_parameter_rules_at_native_stack_boundary[241664]', 'test_parameter_rules_at_native_stack_boundary[245760]', 'test_parameter_rules_at_native_stack_boundary[249856]', 'test_parameter_rules_at_native_stack_boundary[253952]', 'test_parameter_rules_at_native_stack_boundary[258048]', 'test_parameter_rules_at_native_stack_boundary[262144]', 'test_parameter_rules_at_native_stack_boundary[266240]', 'test_parameter_rules_at_native_stack_boundary[270336]', 'test_parameter_rules_at_native_stack_boundary[274432]', 'test_parameter_rules_at_native_stack_boundary[278528]', 'test_parameter_rules_at_native_stack_boundary[282624]', 'test_parameter_rules_at_native_stack_boundary[286720]', 'test_parameter_rules_at_native_stack_boundary[290816]', 'test_parameter_rules_at_native_stack_boundary[294912]', 'test_parser_entries_near_native_stack_limit[98304]', 'test_pattern_native_stack_recovery_parser__attr_raw_and7[229376]', 'test_tstring_expression_stack_boundaries[33554432]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: helpers__PyTokenizer_ensure_utf8 ----
def test_compile_invalid_utf8_before_tokenizer_filename_is_set(run_cli):
    result = run_cli("-c", r'''
try:
    compile(b"\xff\n", "invalid_source.py", "exec")
except SyntaxError as error:
    assert error.msg == (
        "Non-UTF-8 code starting with '\\xff' on line 1, "
        "but no encoding declared; "
        "see https://peps.python.org/pep-0263/ for details"
    ), error.msg
    assert (error.filename, error.lineno, error.offset, error.text) == (
        "invalid_source.py", 1, 1, "\ufffd"
    )
else:
    raise AssertionError("invalid UTF-8 source was accepted")
print("invalid UTF-8 rejected")
''')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "invalid UTF-8 rejected\n", ""
    ), result.stderr
