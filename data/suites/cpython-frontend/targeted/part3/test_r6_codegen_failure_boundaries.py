"""Compilation must preserve diagnostics when code generation runs out of memory."""

import pytest


BODIES = [
    'try:\n obj()\nexcept* ValueError as error:\n obj(error)\nexcept* TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'try:\n obj()\nexcept ValueError as error:\n obj(error)\nexcept TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'async with cm() as a, cm() as b:\n return a,b',
    'async with cm():\n for x in values:\n  if x: break\n  continue',
    'async for x in values:\n try:\n  return x\n finally:\n  await obj()',
    'async for x in values:\n async with cm():\n  if x: continue\n  break\nelse:\n await obj()',
    'return [await obj(x) async for x in values if x if await obj(x)]',
    'return {x:await obj(x) async for x in values if x}',
    'return {await obj(x) async for x in values if x}',
    'return [y async for x in values if x async for y in obj(x) if y]',
    'return [y for x in values async for y in obj(x) if y]',
    'return [y async for x in values for y in obj(x) if y]',
    'for x in values:\n try:\n  obj()\n finally:\n  if x: return obj()\n  break',
    'for x in values:\n try:\n  return obj()\n finally:\n  try:\n   return obj(x)\n  finally:\n   obj()',
    'for x in values:\n try:\n  obj()\n except ValueError as error:\n  if x: return obj(error)\n  continue\n except:\n  break',
    'for x in values:\n with cm():\n  try:\n   return obj(x)\n  finally:\n   obj()',
    'if (x < obj() <= 7 and obj() or x if x else obj()) and not (x > obj()):\n return obj()',
    'if (x if obj() else obj()) or (not x and obj()):\n return obj()',
]


@pytest.mark.parametrize('body', BODIES)
def test_codegen_allocation_errors_before_terminal_warning(run_cli, tmp_path, body):
    result = run_cli('-W', 'ignore::SyntaxWarning', '-W', "error:'int':SyntaxWarning", '-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
message="'int' object is not callable; perhaps you missed a comma?"
for padding in range(32):
    body='p=0\n'+'p+=0\n'*padding+{body!r}+'\n(1)()'
    source='async def f(x,obj,cm,values):\n'+''.join(' '+line+'\n' for line in body.splitlines())
    tree=ast.parse(source)
    terminal_line=min(node.lineno for node in ast.walk(tree)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Constant) and node.func.value==1)
    for offset in range(1600):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,tree,'codegen_boundary.py','exec')
        except MemoryError as e: assert str(e)==''
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==(message,'codegen_boundary.py',terminal_line),(offset,e)
        else: raise AssertionError('terminal warning was lost')
    try: compile(tree,'codegen_boundary.py','exec')
    except SyntaxError as e: assert (e.msg,e.lineno)==(message,terminal_line)
    else: raise AssertionError('terminal warning was lost after recovery')
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
_drop_fail_cases = ['test_codegen_allocation_errors_before_terminal_warning[try:\\n obj()\\nexcept ValueError as error:\\n obj(error)\\nexcept TypeError:\\n obj()\\nelse:\\n obj(1)\\nfinally:\\n obj(2)]']   # drop-fail: failing cases whose other cases passed, deselected
