"""A failed compilation must leave the process able to compile again."""

import pytest


PROGRAMS = [
    'answer = 6 * 7',
    'def f(a=1,/,b=2,*args,c=3,**kw):\n return a+b+c\nanswer=f()',
    'class C:\n x=7\n def f(self): return self.x\nanswer=C().f()',
    'answer=[x*x for x in range(4) if x%2]',
    'answer={x:x*x for x in range(4)}',
    'answer=(f"value={6*7!r}", t"value={6*7!s}")',
    'def f[T: (int,str)=int](x:T)->T: return x\nanswer=f(7)',
    'type Alias[T=int, *Ts=(), **P=[int,str]] = tuple[T,*Ts]\nanswer=7',
    'try:\n raise ValueError("v")\nexcept ValueError as e:\n answer=str(e)\nfinally:\n marker=True',
    'try:\n raise ExceptionGroup("g",[ValueError()])\nexcept* ValueError as e:\n answer=len(e.exceptions)',
    'def f(x):\n match x:\n  case {"x":[a,*rest]} | {"y":[a,*rest]}: return a,rest\n  case _: return None\nanswer=f({"y":[1,2,3]})',
    'from contextlib import nullcontext\nwith nullcontext(7) as x, nullcontext(8) as y:\n answer=x+y',
    'def outer():\n x=7\n def inner():\n  nonlocal x\n  x+=1\n  return x\n return inner\nanswer=outer()()',
    'answer = (lambda a=1,/,b=2,*args,c=3,**kw: a+b+c)(c=7)',
    'def f():\n yield 1\n yield from [2,3]\nanswer=list(f())',
    'async def f(cm,values):\n async with cm as x, cm as y:\n  async for i in values:\n   if i: return x\n   else: continue\n  else: return y\nanswer=7',
    'async def f(values):\n return [await g(i) async for i in values if i]\nanswer=7',
    'async def f(values):\n return {i:await g(i) async for i in values}\nanswer=7',
    'async def f(values):\n return {await g(i) async for i in values}\nanswer=7',
    'async def f(values):\n return (await g(i) async for i in values)\nanswer=7',
    'def f():\n try:\n  return value\n finally:\n  marker=8\nanswer=7',
    'def f():\n for x in values:\n  with cm():\n   try: continue\n   finally: print(x)\nanswer=7',
    'answer=(1 < 2 <= 3, 1 in [1,2], 3 not in {1,2}, None is None)',
    'answer=[*(1,2),3]; answer[0:1]+=[4]; del answer[1:2]',
    'answer=dict(a=1,**dict(b=2)); answer.update(**dict(c=3))',
    'def f(*args,**kw): return args,kw\nanswer=f(1,*(2,3),a=4,**dict(b=5))',
    'answer={**dict(a=1),"b":2,**dict(c=3)}',
    'answer: int=7\nclass C:\n value: list[int]\n def f(self,x:str,/,*args:int,flag:bool=True,**kw:float)->bytes: return b"x"',
    'from __future__ import annotations\nanswer: int=7\nclass C:\n value: list[int]\n def f(self,x:str,/,*args:int,flag:bool=True,**kw:float)->bytes: return b"x"',
    'def outer():\n value=7\n class C:\n  __private=value\n  type Alias[T] = tuple[T,value]\n  def f(self): return __class__.__name__,value\n return C\nanswer=outer()().f()',
    'global answer\nanswer=7\ndef f():\n global answer\n answer+=1',
    'answer=0\nfor x in range(4):\n if x==1: continue\n answer+=x\nelse:\n answer+=10',
    'answer=0\nwhile answer<10:\n answer+=1\n if answer==3: break\nelse: answer=-1',
    'def f(x):\n assert x, "empty"\n if x and x>1 or not x: return 7\n return x if x else 8\nanswer=f(2)',
    'def f(x):\n match x:\n  case C(a,b=c): return a,c\n  case [1,*_,last]: return last\n  case True | None: return 7\n  case _: return 8\nanswer=7',
    'answer=(all(x for x in [1,2]),any(x for x in [0,2]),tuple(x for x in [1,2]),list(x for x in [1,2]),set(x for x in [1,2]),frozenset(x for x in [1,2]))',
    'answer = frozenset({x*x for x in range(4)})',
    'answer = frozenset({1,2,3})',
    'def f[T=int,*Ts=(),**P=[int]](x=7,*,y=8): return x+y\nanswer=f()',
    '@(lambda c:c)\nclass C[T=int](object):\n "doc"\n value=7\nanswer=C.value',
    'import math as m\nfrom math import (sin,cos as c)\nanswer=m.isqrt(49)',
    'lazy import math as m\nlazy from math import isqrt\nanswer=isqrt(49)',
    'answer="é"\nπ=7\n变量=π',
]


@pytest.mark.parametrize('source', PROGRAMS)
def test_compile_single_allocation_failure_recovery(run_cli, tmp_path, source):
    result = run_cli('-c', f'''
import ast, _testcapi, resource, types
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
source={source!r}
baseline=compile(source,'allocation.py','exec')
try: _testcapi.call_with_nomemory(0,0,compile,source,'allocation.py','exec')
except MemoryError as e: assert str(e)==''
else: raise AssertionError('first allocation did not fail')
for offset in range(1,100 if ('yield' in source or 'async ' in source or 'all(x for' in source) else 1200):
    try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,source,'allocation.py','exec')
    except MemoryError as e: assert str(e)==''
    else:
        assert isinstance(code,types.CodeType)
        assert code==baseline
        assert code.co_filename=='allocation.py'
    recovered=compile('answer=6*7','recovered.py','exec')
    namespace={{}}
    exec(recovered,namespace)
    assert namespace['answer']==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


ERRORS = [
    ('f(x=1,2)', 'positional argument follows keyword argument'),
    ('f(**x,*y)', 'iterable argument unpacking follows keyword argument unpacking'),
    ('def f(x=1,y): pass', 'parameter without a default follows parameter with a default'),
    ('lambda *,**kw: 1', 'named parameters must follow bare *'),
    ('with (x as y,)\n pass', "expected ':'"),
    ('try: pass\nexcept* ValueError as e\n pass', "expected ':'"),
    ('[1 2]', 'invalid syntax. Perhaps you forgot a comma?'),
    ('{1:2,3}', "':' expected after dictionary key"),
    ('f"{=}"', "f-string: valid expression required before '='"),
    ('t"{x!z}"', "t-string: invalid conversion character 'z': expected 's', 'r', or 'a'"),
    ('nonlocal x', 'nonlocal declaration not allowed at module level'),
    ('def f():\n global x\n x:int', "annotated name 'x' can't be global"),
    ('type A[T,T]=int', "duplicate type parameter 'T'"),
    ('match x:\n case [a,a]: pass', "multiple assignments to name 'a' in pattern"),
    ('0o8', "invalid digit '8' in octal literal"),
    ("'\\x1'", "(unicode error) 'unicodeescape' codec can't decode bytes in position 0-2: truncated \\xXX escape"),
]


@pytest.mark.parametrize('source,message', ERRORS)
def test_diagnostic_construction_allocation_failure(run_cli, tmp_path, source, message):
    result = run_cli('-c', f'''
import ast, _testcapi, resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
source={source!r}
compile('answer=42','warmup.py','exec')
for offset in range(600):
    try: _testcapi.call_with_nomemory(offset,offset+1,compile,source,'diagnostic.py','exec')
    except MemoryError as e: assert str(e)==''
    except SyntaxError as e:
        expected=[{message!r}]
        if source=="'\\\\x1'": expected.append('(unicode error) unknown error')
        assert e.msg in expected,(offset,e.msg)
        assert e.filename=='diagnostic.py'
    else: raise AssertionError('invalid source compiled')
namespace={{}}
exec(compile('answer=42','recovered.py','exec'),namespace)
assert namespace['answer']==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
