"""OR patterns preserve capture order through allocation and buffer growth."""

import pytest


@pytest.mark.parametrize('width', [3, 9, 17, 33])
@pytest.mark.parametrize('padding_kind', ['instructions', 'labels'])
def test_or_pattern_rotation_recovery(run_cli, tmp_path, width, padding_kind):
    result = run_cli('-W', 'error::SyntaxWarning', '-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
width={width}
names=['capture_'+str(i) for i in range(width)]
orders=[names,names[::-1],names[1:]+names[:1]]
pattern=' | '.join('['+str(i)+','+','.join(order)+']' for i,order in enumerate(orders))
leaf='match subject:\n case '+pattern+':\n  return ('+','.join(names)+',)\nreturn None'
source='def f(subject):\n'+''.join(' '+line+'\n' for line in leaf.splitlines())
ns={{}}
exec(compile(source,'rotations.py','exec'),ns)
for i,order in enumerate(orders):
    subject=[i]+[names.index(name)+100 for name in order]
    assert ns['f'](subject)==tuple(range(100,100+width))
assert ns['f']([99,*range(width)]) is None
errors=diagnostics=0
message="'int' object is not callable; perhaps you missed a comma?"
for padding in range(40):
    prefix=('pass\n' if {padding_kind!r}=='instructions' else 'while subject: break\n')*padding
    body=prefix+'match subject:\n case '+pattern+': pass\n(1)()'
    tree=ast.parse('def f(subject):\n'+''.join(' '+line+'\n' for line in body.splitlines()))
    line=padding+4
    for offset in range(1100):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,tree,'rotations.py','exec')
        except MemoryError as e:
            assert str(e)==''
            errors+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==(message,'rotations.py',line),(padding,offset,e)
            diagnostics+=1
        else: raise AssertionError('terminal diagnostic lost')
assert errors>0 and diagnostics>0
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=180)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
