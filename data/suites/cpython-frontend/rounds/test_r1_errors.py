import pytest


ERRORS = [
    ('0x', 'invalid hexadecimal literal'),
    ('0x__1', 'invalid hexadecimal literal'),
    ('0x1g', 'invalid hexadecimal literal'),
    ('0o', 'invalid octal literal'),
    ('0o8', "invalid digit '8' in octal literal"),
    ('0o18', "invalid digit '8' in octal literal"),
    ('0o1z', 'invalid octal literal'),
    ('0b', 'invalid binary literal'),
    ('0b2', "invalid digit '2' in binary literal"),
    ('0b102', "invalid digit '2' in binary literal"),
    ('0b1z', 'invalid binary literal'),
    ('01', 'leading zeros in decimal integer literals are not permitted; use an 0o prefix for octal integers'),
    ('0_', 'invalid decimal literal'),
    ('1__2', 'invalid decimal literal'),
    ('1_', 'invalid decimal literal'),
    ('1e+', 'invalid decimal literal'),
    ('1.2e_', 'invalid decimal literal'),
    ('.1_', 'invalid decimal literal'),
    ('1jz', 'invalid imaginary literal'),
    ('12abc', 'invalid decimal literal'),
    ('12orange', 'invalid decimal literal'),
    ('12foo', 'invalid decimal literal'),
    ('12nothing', 'invalid decimal literal'),
    ('12egg', 'invalid decimal literal'),
    (')', "unmatched ')'"),
    ('[1)', "closing parenthesis ')' does not match opening parenthesis '['"),
    ('[\n1)', "closing parenthesis ')' does not match opening parenthesis '[' on line 1"),
    ('(1', "'(' was never closed"),
    ('x = \\q', 'unexpected character after line continuation character'),
    ('x = \\', 'unexpected EOF while parsing'),
    ('x\u00a0=1', 'invalid non-printable character U+00A0'),
    ('a€ = 1', "invalid character '€' (U+20AC)"),
    ("'abc", 'unterminated string literal (detected at line 1)'),
    ("'''abc", 'unterminated triple-quoted string literal (detected at line 1)'),
    ("f'abc", 'unterminated f-string literal (detected at line 1)'),
    ("f'''abc", 'unterminated triple-quoted f-string literal (detected at line 1)'),
    ("f'}'", "f-string: single '}' is not allowed"),
    ("f'{1'", "f-string: expecting '}'"),
    ("f'{1!z}'", "f-string: invalid conversion character 'z': expected 's', 'r', or 'a'"),
    ("f'{}'", 'f-string: valid expression required before \'}\''),
    ("f'{1:}'", None),
    ('return 1', "'return' outside function"),
    ('yield 1', "'yield' outside function"),
    ('break', "'break' outside loop"),
    ('continue', "'continue' not properly in loop"),
    ('await f()', "'await' outside function"),
    ('async for x in y: pass', "'async for' outside async function"),
    ('async with x: pass', "'async with' outside async function"),
    ('async def f():\n yield 1\n return 2', "'return' with value in async generator"),
    ('async def f():\n yield from []', "'yield from' inside async function"),
    ('def f(x,x): pass', "duplicate parameter 'x' in function definition"),
    ('def f(x):\n global x', "name 'x' is parameter and global"),
    ('def f(x):\n nonlocal x', "name 'x' is parameter and nonlocal"),
    ('x=1\nglobal x', "name 'x' is assigned to before global declaration"),
    ('print(x)\nglobal x', "name 'x' is used prior to global declaration"),
    ('x:int\nglobal x', "annotated name 'x' can't be global"),
    ('nonlocal x', 'nonlocal declaration not allowed at module level'),
    ('def f():\n nonlocal x', "no binding for nonlocal 'x' found"),
    ('def f():\n global x\n nonlocal x', "name 'x' is nonlocal and global"),
    ('def f():\n from math import *', 'import * only allowed at module level'),
    ('__debug__ = 1', 'cannot assign to __debug__'),
    ('del __debug__', 'cannot delete __debug__'),
    ('[(x:=1) for x in []]', "assignment expression cannot rebind comprehension iteration variable 'x'"),
    ('[x for x in (y:=[])]', 'assignment expression cannot be used in a comprehension iterable expression'),
    ('class C:\n a=[(y:=x) for x in []]', 'assignment expression within a comprehension cannot be used in a class body'),
    ('type A[T,T] = int', "duplicate type parameter 'T'"),
    ('type A = (x:=int)', 'named expression cannot be used within a type alias'),
    ('type A = (yield 1)', 'yield expression cannot be used within a type alias'),
    ('def f[T: (yield 1)](): pass', 'yield expression cannot be used within a TypeVar bound'),
    ('def f(a=1,b): pass', 'parameter without a default follows parameter with a default'),
    ('def f(/,x): pass', 'at least one parameter must precede /'),
    ('def f(a,/,b,/): pass', '/ may appear only once'),
    ('def f(*): pass', 'named parameters must follow bare *'),
    ('def f(*a=1): pass', 'var-positional parameter cannot have default value'),
    ('def f(**a=1): pass', 'var-keyword parameter cannot have default value'),
    ('def f(**a,b): pass', 'parameters cannot follow var-keyword parameter'),
    ('f(x=)', 'expected argument value expression'),
    ('f(x=1,2)', 'positional argument follows keyword argument'),
    ('f(**x,*y)', 'iterable argument unpacking follows keyword argument unpacking'),
    ('f(x=1,x=2)', 'keyword argument repeated: x'),
    ('f(x for x in [], 1)', 'Generator expression must be parenthesized'),
    ('a,b: int', 'only single target (not tuple) can be annotated'),
    ('f(): int', 'illegal target for annotation'),
    ('a+b += 1', "'expression' is an illegal expression for augmented assignment"),
    ('del f()', 'cannot delete function call'),
    ('1 = x', "cannot assign to literal here. Maybe you meant '==' instead of '='?"),
    ('a = b = 1+', 'invalid syntax'),
    ('raise from x', "did you forget an expression between 'raise' and 'from'?"),
    ('raise x from', "did you forget an expression after 'from'?"),
    ('if True\n pass', "expected ':'"),
    ('if True:\npass', "expected an indented block after 'if' statement on line 1"),
    ('try:\n pass', "expected 'except' or 'finally' block"),
    ('try: pass\nexcept: pass\nexcept ValueError: pass', "default 'except:' must be last"),
    ('def f():\n try: pass\n except* ValueError: return', "'break', 'continue' and 'return' cannot appear in an except* block"),
    ('match x:\n case [a,a]: pass', "multiple assignments to name 'a' in pattern"),
    ('match x:\n case [a] | [b]: pass', 'alternative patterns bind different names'),
    ('match x:\n case a: pass\n case 1: pass', "name capture 'a' makes remaining patterns unreachable"),
    ('match x:\n case _: pass\n case 1: pass', 'wildcard makes remaining patterns unreachable'),
    ('match x:\n case {1:a,1:b}: pass', 'mapping pattern checks duplicate key (1)'),
    ('match x:\n case [*a,*b]: pass', 'multiple starred names in sequence pattern'),
    ('match x:\n case C(a=x,a=y): pass', 'attribute name repeated in class pattern: a'),
]


@pytest.mark.parametrize('source,message', [case for case in ERRORS if case[1] is not None])
def test_compile_diagnostic(run_cli, source, message):
    code = f'''try:
    compile({source!r}, 'bad.py', 'exec')
except SyntaxError as e:
    print(type(e).__name__ + ': ' + e.msg)
else:
    raise AssertionError('source unexpectedly compiled')
'''
    result = run_cli('-c', code)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'SyntaxError: ' + message + '\n' or result.stdout == 'IndentationError: ' + message + '\n'
    assert result.stderr == ''


@pytest.mark.parametrize('source,message', [
    ('if 1:\n\tpass\n        pass', 'inconsistent use of tabs and spaces in indentation'),
    ('if 1:\n    pass\n  pass', 'unindent does not match any outer indentation level'),
    (' pass', 'unexpected indent'),
    ('\n'.join(' '*i + 'if 1:' for i in range(101)) + '\n' + ' '*101+'pass', 'too many levels of indentation'),
    ('('*201+'1'+')'*201, 'too many nested parentheses'),
])
def test_layout_limits(run_cli, source, message, tmp_path):
    path = tmp_path / 'layout.py'
    path.write_text(source)
    result = run_cli(str(path))
    assert result.exit_code == 1
    assert result.stdout == ''
    assert result.stderr.splitlines()[-1].split(': ', 1)[1] == message
