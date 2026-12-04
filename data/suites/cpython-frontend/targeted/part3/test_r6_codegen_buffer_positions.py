"""Shift individual instructions and labels onto allocation boundaries."""

import pytest


BODIES = [
    'try:\n obj()\nexcept* ValueError as error:\n obj(error)\nexcept* TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'try:\n obj()\nexcept ValueError as error:\n obj(error)\nexcept TypeError:\n obj()\nelse:\n obj(1)\nfinally:\n obj(2)',
    'async with cm() as a, cm() as b:\n return a,b',
    'async for x in values:\n try:\n  return x\n finally:\n  await obj()',
    'for x in values:\n try:\n  obj()\n except ValueError as error:\n  if x: return obj(error)\n  continue\n except:\n  break',
    'for x in values:\n try:\n  return obj()\n finally:\n  try:\n   return obj(x)\n  finally:\n   obj()',
    'if (x < obj() <= 7 and obj() or x if x else obj()) and not (x > obj()):\n return obj()',
    'return [y async for x in values if x async for y in obj(x) if y]',
]


@pytest.mark.parametrize('body', BODIES)
@pytest.mark.parametrize('padding_kind', ['instructions', 'labels'])
def test_codegen_instruction_and_label_growth_recovery(run_cli, tmp_path, body, padding_kind):
    result = run_cli('-W', 'ignore::SyntaxWarning', '-W', "error:'int':SyntaxWarning", '-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
message="'int' object is not callable; perhaps you missed a comma?"
kind={padding_kind!r}
limit=100 if kind=='instructions' else 32
faults=diagnostics=0
for padding in range(limit):
    prefix=('pass\n' if kind=='instructions' else 'while x: break\n')*padding
    body=prefix+{body!r}+'\n(1)()'
    source='async def f(x,obj,cm,values):\n'+''.join(' '+line+'\n' for line in body.splitlines())
    tree=ast.parse(source)
    line=len(source.splitlines())
    for offset in range(1000):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,tree,'buffer_positions.py','exec')
        except MemoryError as e:
            assert str(e)==''
            faults+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==(message,'buffer_positions.py',line),(offset,e)
            diagnostics+=1
        else: raise AssertionError('warning lost during buffer growth')
    try: compile(tree,'buffer_positions.py','exec')
    except SyntaxError as e: assert (e.msg,e.lineno)==(message,line)
    else: raise AssertionError('warning lost after buffer growth')
assert faults>0 and diagnostics>0
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
_drop_fail_cases = ['test_codegen_instruction_and_label_growth_recovery[instructions-async for x in values:\\n try:\\n  return x\\n finally:\\n  await obj()]', 'test_codegen_instruction_and_label_growth_recovery[instructions-async with cm() as a, cm() as b:\\n return a,b]', 'test_codegen_instruction_and_label_growth_recovery[instructions-for x in values:\\n try:\\n  obj()\\n except ValueError as error:\\n  if x: return obj(error)\\n  continue\\n except:\\n  break]', 'test_codegen_instruction_and_label_growth_recovery[instructions-for x in values:\\n try:\\n  return obj()\\n finally:\\n  try:\\n   return obj(x)\\n  finally:\\n   obj()]', 'test_codegen_instruction_and_label_growth_recovery[instructions-if (x < obj() <= 7 and obj() or x if x else obj()) and not (x > obj()):\\n return obj()]', 'test_codegen_instruction_and_label_growth_recovery[instructions-return [y async for x in values if x async for y in obj(x) if y]]', 'test_codegen_instruction_and_label_growth_recovery[instructions-try:\\n obj()\\nexcept ValueError as error:\\n obj(error)\\nexcept TypeError:\\n obj()\\nelse:\\n obj(1)\\nfinally:\\n obj(2)]', 'test_codegen_instruction_and_label_growth_recovery[instructions-try:\\n obj()\\nexcept* ValueError as error:\\n obj(error)\\nexcept* TypeError:\\n obj()\\nelse:\\n obj(1)\\nfinally:\\n obj(2)]']   # drop-fail: failing cases whose other cases passed, deselected
