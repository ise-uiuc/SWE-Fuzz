"""Optimized builtin generator calls keep semantics and compile diagnostics."""

import pytest


@pytest.mark.parametrize('builtin,expected', [
    ('all',False), ('any',True), ('tuple',(0,1,2)), ('list',[0,1,2]),
    ('set',{0,1,2}), ('frozenset',frozenset({0,1,2})),
])
@pytest.mark.parametrize('padding_kind', ['instructions', 'labels'])
def test_optimized_generator_call_growth(run_cli, tmp_path, builtin, expected, padding_kind):
    result=run_cli('-W','error::SyntaxWarning','-c',rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
expression={builtin!r}+'(x for x in values if x>=0)'
source='def f(values):\n return '+expression
ns={{}}
exec(compile(source,'generator_call.py','exec'),ns)
assert ns['f']([-1,0,1,2])=={expected!r}
# The identity guard must allow a user-provided callable with the same name.
ns[{builtin!r}]=lambda items: ('shadowed',tuple(items))
assert ns['f']([-1,0,1,2])==('shadowed',(0,1,2))
faults=diagnostics=0
message="'int' object is not callable; perhaps you missed a comma?"
for padding in range(80 if {padding_kind!r}=='instructions' else 32):
    prefix=('pass\n' if {padding_kind!r}=='instructions' else 'while values: break\n')*padding
    body=prefix+'answer='+expression+'\n(1)()'
    tree=ast.parse('def f(values):\n'+''.join(' '+line+'\n' for line in body.splitlines()))
    # The generator-entry lookup has an unchecked temporary allocation.
    # Inject into subsequent code generation, after that lookup has finished.
    for offset in range(105+padding,700+padding):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,tree,'generator_call.py','exec')
        except MemoryError as e:
            assert str(e)==''
            faults+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==(message,'generator_call.py',padding+3),(padding,offset,e)
            diagnostics+=1
        else: raise AssertionError('terminal diagnostic lost')
assert faults>0 and diagnostics>0
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''',cwd=tmp_path,timeout=120)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
