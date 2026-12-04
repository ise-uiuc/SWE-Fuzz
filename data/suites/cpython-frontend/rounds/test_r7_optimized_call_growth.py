"""Preserve compile diagnostics when optimized calls grow instruction buffers."""

import pytest


@pytest.mark.parametrize('expression,expected', [
    ('frozenset({value*value for value in values})',frozenset({0,1,4})),
    ('frozenset({values[0],values[1]})',frozenset({0,1})),
])
@pytest.mark.parametrize('padding_kind',['instructions','labels'])
def test_optimized_call_buffer_growth(run_cli,tmp_path,expression,expected,padding_kind):
    result=run_cli('-W','error::SyntaxWarning','-c',rf'''
import ast,resource,_testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
message="'int' object is not callable; perhaps you missed a comma?"
errors=diagnostics=0
for padding in range(100 if {padding_kind!r}=='instructions' else 24):
    prefix=('pass\n' if {padding_kind!r}=='instructions' else 'while values: break\n')*padding
    body=prefix+'result='+{expression!r}+'\n(1)()'
    source='def f(values):\n'+''.join(' '+line+'\n' for line in body.splitlines())
    tree=ast.parse(source)
    line=padding+3
    for offset in range(400):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,tree,'optimized_call.py','exec')
        except MemoryError as e:
            assert str(e)==''
            errors+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==(message,'optimized_call.py',line),(padding,offset,e)
            diagnostics+=1
        else: raise AssertionError('terminal call warning was lost')
assert errors>0 and diagnostics>0
ns={{}}
source='def f(values):\n return '+{expression!r}
exec(compile(source,'optimized_call.py','exec'),ns)
assert ns['f']([0,1,2])=={expected!r}
print('verified')
''',cwd=tmp_path,timeout=180)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
