import pytest


@pytest.mark.parametrize('kind',['while','for','with','async for','async with',
                                 'finally','except','except named','except*','except* named'])
def test_compiler_static_block_limit(run_cli,kind):
    if kind in ['while','for','with','async for','async with']:
        header={'while':'while flag:', 'for':'for x in values:', 'with':'with cm():',
                'async for':'async for x in values:', 'async with':'async with cm():'}[kind]
        body='pass'
        for _ in range(25):
            body=header+'\n'+'\n'.join(' '+line for line in body.splitlines())
    elif kind=='finally':
        body='pass'
        for _ in range(25):
            body='try:\n'+'\n'.join(' '+line for line in body.splitlines())+'\nfinally:\n pass'
    else:
        clause='except* ValueError' if kind.startswith('except*') else 'except ValueError'
        if kind.endswith('named'):
            clause+=' as error'
        body='pass'
        for _ in range(25):
            body='try:\n pass\n'+clause+':\n'+'\n'.join(' '+line for line in body.splitlines())
    source=('async ' if kind.startswith('async') else '')+'def f():\n'+'\n'.join(' '+line for line in body.splitlines())
    result=run_cli('-c',f'''
try: compile({source!r},'blocks.py','exec')
except SyntaxError as e:
    assert e.msg=='too many statically nested blocks',e.msg
    assert e.filename=='blocks.py'
else: raise AssertionError('compiler block limit ignored')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('source,message',[
    ('def f():\n while flag:\n  try: pass\n  except* ValueError: break', "'break', 'continue' and 'return' cannot appear in an except* block"),
    ('def f():\n while flag:\n  try: pass\n  except* ValueError: continue', "'break', 'continue' and 'return' cannot appear in an except* block"),
    ('async def f():\n try: pass\n except* ValueError: return 1', "'break', 'continue' and 'return' cannot appear in an except* block"),
])
def test_exception_group_handler_forbids_nonlocal_control_flow(run_cli,source,message):
    result=run_cli('-c',f'''
try: compile({source!r},'control.py','exec')
except SyntaxError as e: assert e.msg=={message!r},e.msg
else: raise AssertionError('illegal control flow compiled')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
