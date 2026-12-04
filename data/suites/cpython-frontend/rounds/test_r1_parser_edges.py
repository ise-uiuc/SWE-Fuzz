import pytest


CASES = [
    ('print 1', "Missing parentheses in call to 'print'. Did you mean print(...)?"),
    ('exec "pass"', "Missing parentheses in call to 'exec'. Did you mean exec(...)?"),
    ('[1 2]', 'invalid syntax. Perhaps you forgot a comma?'),
    ('["a" value "b"]', 'invalid syntax. Is this intended to be part of the string?'),
    ('x = 1 if True', "expected 'else' after 'if' expression"),
    ('x = 1 if True else', "expected expression after 'else', but statement is given"),
    ('pass if True else 1', "expected expression before 'if', but statement is given"),
    ('[1 if True else *x]', 'cannot unpack only part of a conditional expression'),
    ('{1 if True else **x}', 'cannot use dict unpacking on only part of a conditional expression'),
    ('(a.b := 1)', 'cannot use assignment expressions with attribute'),
    ('([x] := 1)', 'cannot use assignment expressions with list'),
    ('assert x = 1', "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ('assert x, y = 1', "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ('assert x := 1', 'cannot use named expression without parentheses here'),
    ('assert x, y := 1', 'cannot use named expression without parentheses here'),
    ('[**x for x in []]', 'cannot use dict unpacking in list comprehension'),
    ('(**x for x in [])', 'cannot use dict unpacking in generator expression'),
    ('[x,y for x in []]', 'did you forget parentheses around the comprehension target?'),
    ('{x, for x in []}', 'did you forget parentheses around the comprehension target?'),
    ('[x for x []]', "'in' expected after for-loop variables"),
    ('for 1 in []: pass', 'cannot assign to literal'),
    ('(*x)', 'cannot use starred expression here'),
    ('(**x)', 'cannot use dict unpacking here'),
    ('import math from collections', "Did you mean to use 'from ... import ...' instead?"),
    ('import\n', "Expected one or more names after 'import'"),
    ('import math as 1', 'cannot use literal as import target'),
    ('from math import sin as 1', 'cannot use literal as import target'),
    ('from math import sin,', 'trailing comma not allowed without surrounding parentheses'),
    ('from math import\n', "Expected one or more names after 'import'"),
    ('from math lazy import sin', "use 'lazy from ... ' instead of 'from ... lazy import'"),
    ('with x,: pass', 'the last \'with\' item has a trailing comma'),
    ('with x as 1: pass', 'cannot assign to literal'),
    ('with x\n pass', "expected ':'"),
    ('with (x,y)\n pass', "expected ':'"),
    ('with x:\npass', "expected an indented block after 'with' statement on line 1"),
    ('with (x,y):\npass', "expected an indented block after 'with' statement on line 1"),
    ('try:\npass', "expected an indented block after 'try' statement on line 1"),
    ('try: pass\nexcept ValueError: pass\nexcept* TypeError: pass', "cannot have both 'except' and 'except*' on the same 'try'"),
    ('try: pass\nexcept* ValueError: pass\nexcept TypeError: pass', "cannot have both 'except' and 'except*' on the same 'try'"),
    ('try: pass\nexcept ValueError, TypeError as e: pass', "multiple exception types must be parenthesized when using 'as'"),
    ('try: pass\nexcept ValueError\n pass', "expected ':'"),
    ('try: pass\nexcept\n pass', "expected ':'"),
    ('try: pass\nexcept ValueError as e.x: pass', 'cannot use except statement with attribute'),
    ('try: pass\nexcept* ValueError, TypeError as e: pass', "multiple exception types must be parenthesized when using 'as'"),
    ('try: pass\nexcept* ValueError\n pass', "expected ':'"),
    ('try: pass\nexcept*:\n pass', 'expected one or more exception types'),
    ('try: pass\nexcept* ValueError as e.x: pass', 'cannot use except* statement with attribute'),
    ('try: pass\nfinally:\npass', "expected an indented block after 'finally' statement on line 2"),
    ('try: pass\nexcept ValueError:\npass', "expected an indented block after 'except' statement on line 2"),
    ('try: pass\nexcept:\npass', "expected an indented block after 'except' statement on line 2"),
    ('try: pass\nexcept* ValueError:\npass', "expected an indented block after 'except*' statement on line 2"),
    ('match x\n pass', "expected ':'"),
    ('match x:\npass', "expected an indented block after 'match' statement on line 1"),
    ('case 1: pass', 'case statement must be inside match statement'),
    ('match x:\n case 1\n  pass', "expected ':'"),
    ('match x:\n case 1:\n pass', "expected an indented block after 'case' statement on line 2"),
    ('match x:\n case 1 as _: pass', "cannot use '_' as a target"),
    ('match x:\n case 1 as a.b: pass', 'cannot use attribute as pattern target'),
    ('match x:\n case C(a=x,y): pass', 'positional patterns follow keyword patterns'),
    ('match x:\n case {**rest,1:x}: pass', 'double star pattern must be the last (right-most) subpattern in the mapping pattern'),
    ('if x: pass\nelif y\n pass', "expected ':'"),
    ('if x: pass\nelif y:\npass', "expected an indented block after 'elif' statement on line 2"),
    ('if x: pass\nelse:\npass', "expected an indented block after 'else' statement on line 2"),
    ('if x: pass\nelse: pass\nelif y: pass', "'elif' block follows an 'else' block"),
    ('while x\n pass', "expected ':'"),
    ('while x:\npass', "expected an indented block after 'while' statement on line 1"),
    ('for x in y\n pass', "expected ':'"),
    ('for x in y:\npass', "expected an indented block after 'for' statement on line 1"),
    ('def f():\npass', 'expected an indented block after function definition on line 1'),
    ('class C\n pass', "expected ':'"),
    ('class C:\npass', 'expected an indented block after class definition on line 1'),
    ('{1:2,3}', "':' expected after dictionary key"),
    ('{1:}', "expression expected after dictionary key and ':'"),
    ('{1:2,3:}', "expression expected after dictionary key and ':'"),
    ('{*x:1}', 'cannot use a starred expression in a dictionary key'),
    ('{**x:1}', 'cannot use dict unpacking in a dictionary key'),
    ('{1:*x}', 'cannot use a starred expression in a dictionary value'),
    ('{1:**x}', 'cannot use dict unpacking in a dictionary value'),
    ('{1:2,3:*x}', 'cannot use a starred expression in a dictionary value'),
    ('{1:2,3:**x}', 'cannot use dict unpacking in a dictionary value'),
    ('{**x if y else z}', 'invalid double starred expression. Did you forget to wrap the conditional expression in parentheses?'),
    ('[*x if y else z]', 'invalid starred expression. Did you forget to wrap the conditional expression in parentheses?'),
    ('[**x]', 'cannot use dict unpacking here'),
    ('1 + not x', "'not' after an operator must be parenthesized"),
    ('-not x', "'not' after an operator must be parenthesized"),
    ('type A[] = int', 'Type parameter list cannot be empty'),
    ('type A[*Ts: int] = int', 'cannot use bound with TypeVarTuple'),
    ('type A[*Ts: (int,str)] = int', 'cannot use constraints with TypeVarTuple'),
    ('type A[**P: int] = int', 'cannot use bound with ParamSpec'),
    ('type A[**P: (int,str)] = int', 'cannot use constraints with ParamSpec'),
    ('a && b', "invalid syntax.  Maybe you meant 'and' or '&' instead of '&&'?"),
    ('a || b', "invalid syntax.  Maybe you meant 'or' or '|' instead of '||'?"),
    ('a <> b', "invalid syntax.  Maybe you meant '!=' instead of '<>'?"),
    ('a & & b', 'invalid syntax'),
    ('a | | b', 'invalid syntax'),
    ('a < > b', 'invalid syntax'),
    ('f(True=1)', 'cannot assign to True'),
    ('f(False=1)', 'cannot assign to False'),
    ('f(None=1)', 'cannot assign to None'),
    ('f(a.b=1)', 'expression cannot contain assignment, perhaps you meant "=="?'),
    ('f(*x=1)', 'cannot assign to iterable argument unpacking'),
    ('f(**x=1)', 'cannot assign to keyword argument unpacking'),
    ('[x]: int', 'only single target (not list) can be annotated'),
    ('(x,y): int', 'only single target (not tuple) can be annotated'),
    ('def f():\n yield 1 = 2', 'assignment to yield expression not possible'),
]

for parameters, message in [
    ('/,x', 'at least one parameter must precede /'),
    ('x,/,y,/', '/ may appear only once'),
    ('x=1,y', 'parameter without a default follows parameter with a default'),
    ('(x)', 'Lambda expression parameters cannot be parenthesized'),
    ('*x,y,/', '/ must be ahead of *'),
    ('x,/*y', 'expected comma between / and *'),
    ('*', 'named parameters must follow bare *'),
    ('*x=1', 'var-positional parameter cannot have default value'),
    ('*x,*y', '* may appear only once'),
    ('**x=1', 'var-keyword parameter cannot have default value'),
    ('**x,y', 'parameters cannot follow var-keyword parameter'),
    ('**x,*y', 'parameters cannot follow var-keyword parameter'),
]:
    CASES.append((f'lambda {parameters}: 1', message))

for prefix in ('f', 't'):
    for content, message in [
        ('{=}', "valid expression required before '='"),
        ('{!r}', "valid expression required before '!'"),
        ('{:x}', "valid expression required before ':'"),
        ('{}', "valid expression required before '}'"),
        ('{;}', "expecting a valid expression after '{'"),
        ('{x y}', "invalid syntax. Perhaps you forgot a comma?"),
        ('{x= y}', "expecting '!', or ':', or '}'"),
        ('{x!}', 'missing conversion character'),
        ('{x!:}', 'missing conversion character'),
        ('{x!1}', 'invalid conversion character'),
        ('{x!s y}', "expecting ':' or '}'"),
        ('{lambda x: x}', 'lambda expressions are not allowed without parentheses'),
        ('{x!ab}', "invalid conversion character 'ab': expected 's', 'r', or 'a'"),
    ]:
        msg = message if message.startswith('invalid syntax.') else f'{prefix}-string: {message}'
        CASES.append((prefix + repr(content), msg))

for prefixes, message in [('ub', "'u' and 'b'"), ('ur', "'u' and 'r'"), ('uf', "'u' and 'f'"), ('ut', "'u' and 't'"), ('bf', "'b' and 'f'"), ('bt', "'b' and 't'"), ('ft', "'f' and 't'")]:
    CASES.append((prefixes + "'x'", message + ' prefixes are incompatible'))

for source in ["t'a' 'b'", "'a' t'b'", "f'a' t'b'", "t'a' f'b'", "b'a' t'b'"]:
    CASES.append((source, 'cannot mix t-string literals with string or bytes literals'))
CASES.append(("b'a' 'b'", 'cannot mix bytes and nonbytes literals'))


@pytest.mark.parametrize('source,message', CASES)
def test_parser_second_pass(run_cli, source, message):
    code = f'''try:
    compile({source!r}, 'edge.py', 'exec')
except SyntaxError as e:
    print(e.msg)
else:
    raise AssertionError('source unexpectedly compiled')
'''
    result = run_cli('-c', code)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == message + '\n'
    assert result.stderr == ''


def test_type_comments_and_function_types(run_cli):
    result = run_cli('-c', r'''
import ast
for text, expected in [
    ('() -> int', (0,'int')),
    ('(int,str) -> bool', (2,'bool')),
    ('(*int) -> str', (1,'str')),
    ('(**int) -> str', (1,'str')),
    ('(int,*str) -> bool', (2,'bool')),
    ('(int,**str) -> bool', (2,'bool')),
    ('(*int,**str) -> bool', (2,'bool')),
    ('(int,*str,**float) -> bool', (3,'bool')),
]:
    tree = ast.parse(text, mode='func_type')
    assert (len(tree.argtypes),tree.returns.id) == expected
src = 'x = 1 # type: int\n# type: ignore[assignment]\nfor a in []: # type: str\n pass\nwith cm() as b: # type: int\n pass\ndef f(x): # type: (int) -> str\n return str(x)\n'
t = ast.parse(src, type_comments=True)
assert [n.type_comment for n in t.body] == ['int','str','int','(int) -> str']
assert [(n.lineno,n.tag) for n in t.type_ignores] == [(2,'[assignment]')]
exec(compile(ast.parse('x=1 # type: int\n',type_comments=True), 'types', 'exec'))
for src,msg in [('pass # type: int\n','invalid syntax'), ('def f(): # type: () -> int\n # type: () -> int\n pass\n','Cannot have two type comments on def')]:
    try: ast.parse(src,type_comments=True)
    except SyntaxError as e: assert e.msg == msg, e.msg
    else: raise AssertionError(src)
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', '')
