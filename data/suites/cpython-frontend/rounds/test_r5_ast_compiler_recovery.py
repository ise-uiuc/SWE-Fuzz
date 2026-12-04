"""Reach compiler failures without spending allocations on source parsing."""

import pytest


BODIES = [
    'try:\n obj()\nexcept* ValueError as e:\n obj(e)\nexcept* TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'try:\n obj()\nexcept ValueError as e:\n obj(e)\nexcept TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'try:\n obj()\nexcept:\n return 42',
    'async with cm() as a, cm() as b:\n return a,b',
    'with cm() as a, cm() as b:\n return a,b',
    'async for x in values:\n if x: break\n else: continue\nelse:\n return 42',
    'async for x in values:\n try:\n  return x\n finally:\n  await obj()',
    'return [await obj(x) async for x in values if x if await obj(x)]',
    'return {x:await obj(x) async for x in values if x}',
    'return {await obj(x) async for x in values if x}',
    'return (await obj(x) async for x in values if x)',
    'return [y async for x in values if x async for y in obj(x) if y]',
    'return {x:y async for x in values async for y in obj(x) if y}',
    'return [y for x in values async for y in obj(x) if y]',
    'return [y async for x in values for y in obj(x) if y]',
    'return [y for x in values for y in [obj(x)] if y]',
    'return [y for x in values for y in (obj(x),) if y]',
    'return [y for x in values for y in [*obj(x)] if y]',
    'if (x < obj() <= 7 and obj() or x if x else obj()) and not (x > obj()):\n return 42',
    'if (x if obj() else obj()) or (not x and obj()):\n return 42',
    'try:\n raise ValueError(x) from obj()\nfinally:\n obj()',
    'for x in values:\n try:\n  if x: continue\n  break\n finally:\n  obj()',
    'for x in values:\n with cm():\n  try:\n   return x\n  finally:\n   obj()',
    'class C[T: (int,str)=int]:\n "doc"\n a: T\n type Alias[U=T]=tuple[T,U]\n def g(self): return __class__,x\nreturn C',
    'def g[T=int,*Ts=(),**P=[int]](a:T=1,/,*,b:T=2)->T:\n "doc"\n return a+b\nreturn g',
    'async def g[T=int,*Ts=(),**P=[int]](a:T=1,/,*,b:T=2)->T:\n "doc"\n return a+b\nreturn g',
    'type Alias[T=int]=tuple[T,x]\nreturn Alias',
    'match x:\n case {1:[a,*rest],2:b,**tail} | {3:[a,*rest],4:b,**tail}:\n  return a,rest,b,tail\n case C(a,b=b):\n  return a,b',
    'def g():\n nonlocal x\n x+=1\n return x\nreturn g',
    'global external\nexternal=x\ndef g():\n global external\n return external\nreturn g',
    'obj.field+=x\nobj[x]+=x\nobj[1:3]+=values\ndel obj.field,obj[x],obj[1:3]',
    'return obj(x,*(x,x),flag=x,**values)',
    'return f"prefix{x=!r:>{obj()}}tail", t"prefix{x=!a:>{obj()}}tail"',
]


@pytest.mark.parametrize('body', BODIES)
def test_ast_compilation_allocation_and_instruction_growth(run_cli, tmp_path, body):
    result = run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
body={body!r}
for padding in range(0,30,3):
    source='async def f(x,obj,cm,values):\n'+''.join(' '+line+'\n' for line in ('p=0\n'+'p+=0\n'*padding+body).splitlines())
    tree=ast.parse(source)
    baseline=compile(tree,'ast_compiler.py','exec')
    assert baseline.co_names==('f',)
    # Async bytecode's cold-block optimizer has an unchecked allocation;
    # keep its failures in AST conversion/symbol analysis, before that stage.
    limit=100 if ('async ' in body or 'await ' in body) else 1600
    for offset in range(limit):
        try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,tree,'ast_compiler.py','exec')
        except MemoryError as e: assert str(e)==''
        else:
            assert code==baseline
            assert code.co_filename=='ast_compiler.py'
    namespace={{}}
    exec(compile(tree,'ast_compiler.py','exec'),namespace)
    assert namespace['f'].__code__.co_argcount==4
    assert namespace['f'].__code__.co_varnames[:4]==('x','obj','cm','values')
assert eval(compile(ast.parse('6*7',mode='eval'),'recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
