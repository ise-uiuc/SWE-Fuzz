"""Exercise symbol-table rejection and propagation through CLI compilation."""


def checked(run_cli, code):
    result = run_cli('-c', code + '\nprint("verified")\n')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


def test_reserved_name_binding_paths(run_cli):
    checked(run_cli, r'''
sources=[
 'def __debug__(): pass', 'async def __debug__(): pass', 'class __debug__: pass',
 'type __debug__ = int', 'type A[__debug__] = int', 'def f[__debug__](): pass',
 'import math as __debug__', 'from math import sin as __debug__',
 'lazy import math as __debug__', 'lazy from math import sin as __debug__',
 'try: pass\nexcept Exception as __debug__: pass',
 'try: pass\nexcept* Exception as __debug__: pass',
 'for __debug__ in []: pass', 'with x as __debug__: pass',
 'async def f():\n async for __debug__ in x: pass',
 'async def f():\n async with x as __debug__: pass',
 'obj.__debug__=1', 'obj.__debug__+=1',
 'x: int = (__debug__:=1)', '(x): int = (__debug__:=1)',
 'x, * __debug__ = []', '[__debug__]=[]',
 'match x:\n case __debug__: pass', 'match x:\n case [*__debug__]: pass',
 'match x:\n case {**__debug__}: pass',
 'match x:\n case C(__debug__): pass',
 'match x:\n case 1 as __debug__: pass',
 'def f(*__debug__): pass', 'def f(**__debug__): pass',
 'def f(*, __debug__=1): pass', 'lambda __debug__: 1',
]
for source in sources:
    try: compile(source,'reserved.py','exec')
    except SyntaxError as e: assert e.msg=='cannot assign to __debug__', (source,e.msg)
    else: raise AssertionError(source)
for source in ['del obj.__debug__', 'del [__debug__]', 'del (__debug__,x)']:
    try: compile(source,'reserved.py','exec')
    except SyntaxError as e: assert e.msg=='cannot delete __debug__', (source,e.msg)
    else: raise AssertionError(source)
''')


def test_invalid_binding_inside_expression_nodes(run_cli):
    checked(run_cli, r'''
bad='(__debug__:=1)'
expressions=[bad+' and x', 'x or '+bad, bad+'+x', 'x+'+bad, '-'+bad,
 '(lambda x='+bad+': x)', '(lambda *,x='+bad+': x)', '(lambda: '+bad+')',
 'x if '+bad+' else y', bad+' if x else y', 'x if y else '+bad,
 '{'+bad+':x}', '{x:'+bad+'}', '{**'+bad+'}', '{'+bad+'}',
 bad+' < x', 'x < '+bad, bad+'()', 'f('+bad+')', 'f(x='+bad+')',
 bad+'.x', bad+'[x]', 'x['+bad+']', 'x['+bad+':]', 'x[:'+bad+']',
 'x[::'+bad+']', '[*'+bad+']', '('+bad+',)', '['+bad+']',
 'f"{'+bad+'}"', 'f"{x:{'+bad+'}}"', 't"{'+bad+'}"', 't"{x:{'+bad+'}}"',
 '[x for x in '+bad+']', '{x for x in '+bad+'}', '{x:x for x in '+bad+'}',
 '(x for x in '+bad+')',
]
for expression in expressions:
    source='def f():\n return '+expression
    try: compile(source,'expr.py','exec')
    except SyntaxError as e:
        expected='assignment expression cannot be used in a comprehension iterable expression' if ' for x in ' in expression else 'cannot assign to __debug__'
        assert e.msg==expected, (source,e.msg)
    else: raise AssertionError(source)
for expr in ['(yield '+bad+')','(yield from '+bad+')','await '+bad]:
    source=('async ' if expr.startswith('await') else '')+'def f():\n '+expr
    try: compile(source,'yield.py','exec')
    except SyntaxError as e: assert e.msg=='cannot assign to __debug__', (source,e.msg)
    else: raise AssertionError(source)
''')


def test_invalid_binding_inside_statement_nodes(run_cli):
    checked(run_cli, r'''
bad='(__debug__:=1)'
sources=[
 'def f(x='+bad+'): pass', 'def f(*, x='+bad+'): pass',
 '@'+bad+'\ndef f(): pass', '@'+bad+'\nclass C: pass',
 'class C('+bad+'): pass', 'class C(metaclass='+bad+'): pass',
 'def f():\n return '+bad, 'x='+bad, 'x += '+bad,
 'for x in '+bad+': pass', 'for x in []:\n __debug__=1',
 'for x in []: pass\nelse:\n __debug__=1',
 'while '+bad+': pass', 'while x:\n __debug__=1',
 'while x: pass\nelse:\n __debug__=1',
 'if '+bad+': pass', 'if x:\n __debug__=1', 'if x: pass\nelse:\n __debug__=1',
 'match '+bad+':\n case _: pass', 'match x:\n case _ if '+bad+': pass',
 'match x:\n case _:\n  __debug__=1',
 'raise '+bad, 'raise x from '+bad, 'assert '+bad, 'assert x, '+bad,
 'try:\n __debug__=1\nexcept: pass',
 'try: pass\nexcept '+bad+': pass', 'try: pass\nexcept:\n __debug__=1',
 'try: pass\nexcept: pass\nelse:\n __debug__=1',
 'try: pass\nfinally:\n __debug__=1',
 'try:\n __debug__=1\nexcept* Exception: pass',
 'try: pass\nexcept* '+bad+': pass',
 'try: pass\nexcept* Exception:\n __debug__=1',
 'try: pass\nexcept* Exception: pass\nelse:\n __debug__=1',
 'try: pass\nexcept* Exception: pass\nfinally:\n __debug__=1',
 'with '+bad+': pass', 'with x:\n __debug__=1',
 'async def f(x='+bad+'): pass', 'async def f(*, x='+bad+'): pass',
 '@'+bad+'\nasync def f(): pass', 'async def f():\n __debug__=1',
 'async def f():\n async with '+bad+': pass',
 'async def f():\n async with x:\n  __debug__=1',
 'async def f():\n async for x in '+bad+': pass',
 'async def f():\n async for x in y:\n  __debug__=1',
 'async def f():\n async for x in y: pass\n else:\n  __debug__=1',
]
for source in sources:
    try: compile(source,'stmt.py','exec')
    except SyntaxError as e: assert e.msg=='cannot assign to __debug__', (source,e.msg)
    else: raise AssertionError(source)
''')


def test_annotation_errors_in_nested_expressions(run_cli):
    checked(run_cli, r'''
bad='(yield 1)'
for expr in [bad+' + x', 'x + '+bad, 'not '+bad, bad+' and x',
             bad+' if x else y', 'x if '+bad+' else y', 'x if y else '+bad,
             '{'+bad+': x}', '{x:'+bad+'}', '{'+bad+'}', '['+bad+']',
             '('+bad+',)', bad+' < x', 'x < '+bad, 'f('+bad+')',
             'f(x='+bad+')', bad+'.x', bad+'[x]', 'x['+bad+']',
             'x['+bad+':]', 'x[:'+bad+']', 'x[::'+bad+']',
             'f"{'+bad+'}"', 't"{'+bad+'}"']:
    for template in ['type A = {}','x: {}','def f(x: {}): pass',
                     'async def f() -> {}: pass','class C[T: {}]: pass',
                     'type A[T = {}] = T','type A[*Ts = {}] = int','type A[**P = {}] = int']:
        source=template.format(expr)
        scope=('type alias' if template.startswith('type A =') else
               ('TypeVar constraint' if expr=='('+bad+',)' else 'TypeVar bound') if template.startswith('class C') else
               'TypeVar default' if '[T =' in template else
               'TypeVarTuple default' if '[*Ts =' in template else
               'ParamSpec default' if '[**P =' in template else 'annotation')
        expected='yield expression cannot be used within '+('an annotation' if scope=='annotation' else 'a '+scope)
        try: compile(source,'annotation.py','exec')
        except SyntaxError as e: assert e.msg==expected, (source,e.msg)
        else: raise AssertionError(source)
''')


def test_parenthesized_annotations_and_nonlocal_cells(run_cli):
    checked(run_cli, r'''
import symtable
x=4
def outer():
    y=6
    def f():
        global x
        nonlocal y
        (x): Missing
        (y): Missing
        (x): Missing=7
        (y): Missing=9
        return x,y
    return f
assert outer()()==(7,9) and x==7
class C:
    (x): Missing
    z=1
    z: int
assert C.__annotations__=={'z':int}
source='def outer():\n x=1\n class C:\n  global x\n  type A = x\n return C\n'
table=symtable.symtable(source,'cells','exec')
outertable=next(t for t in table.get_children() if t.get_name()=='outer')
cls=next(t for t in outertable.get_children() if t.get_name()=='C')
assert cls.lookup('x').is_declared_global()
''')
