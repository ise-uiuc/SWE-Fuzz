import pytest


def checked(run_cli, source, *args):
    result=run_cli(*args,'-c',source+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('future',[False,True])
def test_module_annotations_track_executed_statements(run_cli,future):
    source=r'''
from contextlib import nullcontext
always: int
if flag:
    yes: str
else:
    no: bytes
for i in []:
    skipped: Missing
else:
    loop_else: tuple
while flag:
    loop: float
    break
else:
    while_else: bool
try:
    raise ValueError
except ValueError:
    handler: list
else:
    no_handler: Missing
finally:
    final: dict
with nullcontext():
    context: set
match flag:
    case True: matched: frozenset
    case _: other: bytearray
'''
    if future:
        source='from __future__ import annotations\n'+source
    checked(run_cli,f'''
import types,annotationlib
for flag in [False,True]:
    module=types.ModuleType('annotations')
    module.flag=flag
    exec(compile({source!r},'annotations.py','exec'),module.__dict__)
    expected=dict(always=int,loop_else=tuple,handler=list,final=dict,context=set)
    expected.update(dict(yes=str,loop=float,matched=frozenset) if flag else dict(no=bytes,while_else=bool,other=bytearray))
    if {future!r}: expected={{k:v.__name__ for k,v in expected.items()}}
    assert annotationlib.get_annotations(module)==expected,annotationlib.get_annotations(module)
''')


def test_top_level_async_statements_set_module_coroutine_flag(run_cli):
    checked(run_cli,r'''
import ast,asyncio,inspect
events=[]
class CM:
    async def __aenter__(self): events.append('enter'); return 7
    async def __aexit__(self,*args): events.append('exit'); return False
async def numbers():
    for i in range(3): yield i
for source,expected in [
    ('values=[]\nasync for i in numbers():\n values.append(i)\nelse:\n values.append(9)',[0,1,2,9]),
    ('values=[]\nasync with CM() as x:\n values.append(x)',[7]),
    ('values=[i async for i in numbers()]',[0,1,2]),
]:
    ns={'numbers':numbers,'CM':CM}
    code=compile(source,'top_async.py','exec',ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    assert code.co_flags & inspect.CO_COROUTINE
    asyncio.run(eval(code,ns))
    assert ns['values']==expected
assert events==['enter','exit']
plain=compile('def f(): pass','plain.py','exec',ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
assert not plain.co_flags & inspect.CO_COROUTINE
''')


def test_async_generator_call_optimization_falls_back(run_cli):
    checked(run_cli,r'''
import asyncio
async def numbers():
    for i in range(3): yield i
async def collect(gen): return [i async for i in gen]
async def identity(i): return i
async def main():
    assert await collect(i async for i in numbers())==[0,1,2]
    assert await collect(await identity(i) for i in [0,1,2])==[0,1,2]
    for name in ['all','any','tuple','list','set','frozenset']:
        ns={}
        exec('async def f(numbers):\n return '+name+'(i async for i in numbers())',ns)
        try: await ns['f'](numbers)
        except TypeError as e: assert str(e)=="'async_generator' object is not iterable",str(e)
        else: raise AssertionError(name)
asyncio.run(main())
''')


def test_annotation_class_namespace_overrides_enclosing_cell(run_cli):
    checked(run_cli,r'''
x=str
def outer():
    x=int
    class Explicit:
        global x
        type Alias = x
        value: x
        def f(self,v:x): return v
    class Bound:
        x=bytes
        type Alias = x
        value: x
    class Nonlocal:
        nonlocal x
        type Alias = x
        value: x
    return Explicit,Bound,Nonlocal
Explicit,Bound,Nonlocal=outer()
assert Explicit.Alias.__value__ is str
assert Explicit.__annotations__=={'value':str}
assert Explicit.f.__annotations__=={'v':str}
assert Bound.Alias.__value__ is bytes and Bound.__annotations__=={'value':bytes}
assert Nonlocal.Alias.__value__ is int and Nonlocal.__annotations__=={'value':int}
''')


@pytest.mark.parametrize('expression',[
    'all((1)() for i in [])', 'any((1)() for i in [])',
    'list((1)() for i in [])', 'tuple((1)() for i in [])',
    'set((1)() for i in [])', 'frozenset((1)() for i in [])',
    'frozenset({(1)()})', 'frozenset({(1)() for i in []})',
])
def test_builtin_call_optimization_propagates_compile_errors(run_cli,expression):
    checked(run_cli,f'''
try: compile({expression!r},'builtin_warning.py','eval')
except SyntaxError as e: assert e.msg=="'int' object is not callable; perhaps you missed a comma?",e.msg
else: raise AssertionError('warning swallowed')
''','-W','error::SyntaxWarning')
