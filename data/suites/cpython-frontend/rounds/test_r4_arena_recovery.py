"""Shift parser arena boundaries across grammar actions and check recovery."""

import pytest


@pytest.mark.parametrize('operator', ['+=', '-=', '*=', '/=', '//=', '%=', '**=',
                                    '<<=', '>>=', '&=', '|=', '^=', '@='])
def test_augmented_assignment_arena_recovery(run_cli, tmp_path, operator):
    program = f'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
for padding in range(32):
    source='pass\\n'*padding+'x=1\\n'+('x '+{operator!r}+' 2\\n')*40
    baseline=compile(source,'arena.py','exec')
    for offset in range(900):
        try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,source,'arena.py','exec')
        except MemoryError as e: assert str(e)==''
        else:
            assert code==baseline
            assert code.co_names==('x',)
    namespace={{}}
    exec(compile('x=42','recovered.py','exec'),namespace)
    assert namespace['x']==42
print('verified')
'''
    result = run_cli('-c', program, cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('fragment', [
    'def f(a=1,/,b=2,*args,c=3,**kw): return a+b+c\n',
    'def f(a,/,b,*args,c,**kw): return a,b,args,c,kw\n',
    '@decorator\ndef f(a=1): return a\n',
    '@decorator\nclass C(Base,metaclass=Meta): pass\n',
    'match subject:\n case {1:a,2:b,**rest}: pass\n',
    'match subject:\n case C(1,a,x=b): pass\n',
    'x = lambda a=1,/,b=2,*args,c=3,**kw: a+b+c\n',
    'x = [item for item in values if item for y in other if y]\n',
    'x = f"{{prefix}}{value=!r:>{width}}"\n',
    'x = t"{{prefix}}{value=!r:>{width}}"\n',
])
def test_grammar_action_arena_recovery(run_cli, tmp_path, fragment):
    result = run_cli('-c', f'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
for padding in range(24):
    source='pass\\n'*padding+{fragment!r}*8
    baseline=compile(source,'actions.py','exec')
    for offset in range(1100):
        try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,source,'actions.py','exec')
        except MemoryError as e: assert str(e)==''
        else:
            assert code==baseline
            assert code.co_filename=='actions.py'
    assert eval(compile('1+2','recovered.py','eval'))==3
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
