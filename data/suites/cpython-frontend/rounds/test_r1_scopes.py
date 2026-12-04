import pytest


SCOPE_ERRORS = [
    ('def f():\n x=1\n nonlocal x', "name 'x' is assigned to before nonlocal declaration"),
    ('def f():\n print(x)\n nonlocal x', "name 'x' is used prior to nonlocal declaration"),
    ('def f():\n x:int\n nonlocal x', "annotated name 'x' can't be nonlocal"),
    ('def f():\n global x\n x:int', "annotated name 'x' can't be global"),
    ('def f():\n nonlocal x\n x:int', "annotated name 'x' can't be nonlocal"),
    ('def f[T]():\n def g():\n  nonlocal T', "nonlocal binding not allowed for type parameter 'T'"),
    ('[x for x in [] if (y:=1) for y in []]', "comprehension inner loop cannot rebind assignment expression target 'y'"),
    ('[x async for x in y]', 'asynchronous comprehension outside of an asynchronous function'),
    ('def f():\n [(yield x) for x in []]', "'yield' inside list comprehension"),
    ('def f():\n {(yield x) for x in []}', "'yield' inside set comprehension"),
    ('def f():\n {x:(yield x) for x in []}', "'yield' inside dict comprehension"),
    ('def f():\n ((yield x) for x in [])', "'yield' inside generator expression"),
    ('def f():\n [(yield from x) for x in []]', "'yield' inside list comprehension"),
    ('x: (y:=1)', 'named expression cannot be used within an annotation'),
    ('x: (yield 1)', 'yield expression cannot be used within an annotation'),
    ('x: (yield from [])', 'yield expression cannot be used within an annotation'),
    ('x: await f()', 'await expression cannot be used within an annotation'),
    ('def f(x: (y:=1)): pass', 'named expression cannot be used within an annotation'),
    ('def f[T: (x:=int)](): pass', 'named expression cannot be used within a TypeVar bound'),
    ('def f[T: await f()](): pass', 'await expression cannot be used within a TypeVar bound'),
    ('type A[T = (x:=int)] = T', 'named expression cannot be used within a TypeVar default'),
    ('type A[*Ts = (x:=int)] = int', 'named expression cannot be used within a TypeVarTuple default'),
    ('type A[**P = (x:=int)] = int', 'named expression cannot be used within a ParamSpec default'),
    ('type A = await f()', 'await expression cannot be used within a type alias'),
    ('type A = [(x:=1) for y in []]', 'assignment expression within a comprehension cannot be used in a type alias'),
    ('class C[T: [(x:=1) for y in []]]: pass', 'assignment expression within a comprehension cannot be used in a TypeVar bound'),
    ('class C[T]([(x:=1) for y in []]): pass', 'assignment expression within a comprehension cannot be used within the definition of a generic'),
    ('class C[T]((x:=object)): pass', 'named expression cannot be used within the definition of a generic'),
    ('class C[T]((yield object)): pass', 'yield expression cannot be used within the definition of a generic'),
    ('class C[T](await f()): pass', 'await expression cannot be used within the definition of a generic'),
    ('x=1\nfrom __future__ import annotations', 'from __future__ imports must occur at the beginning of the file'),
    ('def f():\n from __future__ import annotations', 'from __future__ imports must occur at the beginning of the file'),
    ('lazy from math import *', 'lazy from ... import * is not allowed'),
    ('def f():\n lazy import math', 'lazy import not allowed inside functions'),
    ('class C:\n lazy import math', 'lazy import not allowed inside classes'),
    ('try:\n lazy import math\nexcept: pass', 'lazy import not allowed inside try/except blocks'),
    ('def f():\n lazy from math import sin', 'lazy from ... import not allowed inside functions'),
    ('class C:\n lazy from math import sin', 'lazy from ... import not allowed inside classes'),
    ('try:\n lazy from math import sin\nfinally: pass', 'lazy from ... import not allowed inside try/except blocks'),
    ('class C(metaclass=type,metaclass=type): pass', 'keyword argument repeated: metaclass'),
    ('def f(__debug__): pass', 'cannot assign to __debug__'),
    ('def f():\n global __debug__\n __debug__=1', 'cannot assign to __debug__'),
]


@pytest.mark.parametrize('source,message', SCOPE_ERRORS)
def test_scope_diagnostics(run_cli, source, message):
    result = run_cli('-c', f'''try:
    compile({source!r}, 'scope.py', 'exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('expected SyntaxError')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == message + '\n'
    assert result.stderr == ''


def test_nested_scope_resolution(run_cli):
    result = run_cli('-c', r'''
import symtable
def outer():
    x=5
    class C:
        x=10
        values=[x for i in range(2)]
        def method(self): return x
    def f():
        nonlocal x
        values=[(x:=i) for i in range(3)]
        return values, x
    return C,f
C,f=outer()
assert C.values == [5,5] and C().method()==5
assert f() == ([0,1,2],2) and C().method()==2
x=0
def writeglobal():
    global x
    return [(x:=i) for i in range(3)]
assert writeglobal()==[0,1,2] and x==2
def nestedcomp():
    y=-1
    values=[[(y:=i+j) for j in range(2)] for i in range(2)]
    return values,y
assert nestedcomp()==([[0,1],[1,2]],2)
def cellcomp():
    return [lambda: i for i in range(3)]
assert [f() for f in cellcomp()] == [2,2,2]
def freecomp(a): return [a+i for i in range(2)]
assert freecomp(4)==[4,5]
source='x=1\\ndef outer(a):\\n b=2\\n def inner():\\n  nonlocal b\\n  return a+b+x\\n return inner\\n'.replace('\\n','\n')
table=symtable.symtable(source,'symbols.py','exec')
assert table.get_type()==symtable.SymbolTableType.MODULE
outertable=next(c for c in table.get_children() if c.get_name()=='outer')
assert outertable.get_parameters()==('a',)
assert outertable.get_locals()==('a','b','inner')
innertable=next(c for c in outertable.get_children() if c.get_name()=='inner')
assert innertable.get_frees()==('b','a')
assert innertable.lookup('b').is_nonlocal()
assert innertable.lookup('x').is_global()
print('verified')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


@pytest.mark.parametrize('source,version,message', [
    ('a @ b',4,"The '@' operator is"),
    ('a @= b',4,"The '@' operator is"),
    ('x:int=1',5,'Variable annotation syntax is'),
    ('x.a:int=1',5,'Variable annotations syntax is'),
    ('async def f(): pass',4,'Async functions are'),
    ('async for x in y: pass',4,'Async for loops are'),
    ('async with x: pass',4,'Async with statements are'),
    ('async def f():\n await x',4,'Await expressions are'),
    ('[x async for x in y]',5,'Async comprehensions are'),
    ('(x:=1)',7,'Assignment expressions are'),
    ('def f(x,/): pass',7,'Positional-only parameters are'),
    ('lambda x,/: x',7,'Positional-only parameters are'),
    ('try: pass\nexcept* ValueError: pass',10,'Exception groups are'),
    ('match x:\n case 1: pass',9,'Pattern matching is'),
    ('type A = int',11,'Type statement is'),
    ('def f[T](): pass',11,'Type parameter lists are'),
    ('type A[T=int] = T',12,'Type parameter defaults are'),
    ('t"hello"',13,'t-strings are'),
])
def test_feature_version_checks(run_cli, source, version, message):
    result = run_cli('-c', f'''import ast
try: ast.parse({source!r}, feature_version=(3,{version}))
except SyntaxError as e: print(e.msg)
else: raise AssertionError('unsupported syntax accepted')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f'{message} only supported in Python 3.{version+1} and greater\n'
    assert result.stderr == ''
