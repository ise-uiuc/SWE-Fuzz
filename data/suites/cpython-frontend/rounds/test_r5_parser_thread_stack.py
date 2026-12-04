"""The parser rejects deep input cleanly on bounded native thread stacks."""

import pytest


@pytest.mark.parametrize('stack_size', range(131072, 262145, 8192))
def test_parser_native_stack_checks_and_recovery(run_cli, stack_size):
    result = run_cli('-c', rf'''
import threading
threading.stack_size({stack_size})
n=199
deep='('*n+'1'+')'*n
sources=[
    '-'*5000+'1', '+'*5000+'1', '~'*5000+'1', 'not '*5000+'True',
    '**'.join(['1']*5000), 'lambda: '*5000+'1',
    'x if x else '*5000+'1',
    deep, '['*n+'1'+']'*n, '('*n+'1'+',)'*n,
    '{{1:'*n+'1'+'}}'*n, '{{'*n+'1'+'}}'*n,
    '('*n+'x'+' for x in xs)'*n, '['*n+'x'+' for x in xs]'*n,
    'f('*n+'1'+')'*n, 'x['*n+'0'+']'*n, 'x[:'*n+'0'+']'*n,
    'f"{{'*n+'1'+'}}"'*n, 't"{{'*n+'1'+'}}"'*n,
]
sources += [template.replace('DEEP',deep) for template in [
    'x=DEEP', 'x+=DEEP', 'obj[DEEP]=1', 'obj[DEEP]+=1', 'del obj[DEEP]',
    'return DEEP', 'raise DEEP', 'raise ValueError from DEEP',
    'assert DEEP', 'assert x,DEEP', 'if DEEP: pass', 'while DEEP: pass',
    'for x in DEEP: pass', 'with DEEP: pass',
    'def f(x=DEEP): pass', 'def f(x:DEEP): pass', 'def f()->DEEP: pass',
    'def f(*args:DEEP): pass', 'def f(**kw:DEEP): pass',
    'class C(DEEP): pass', 'class C(metaclass=DEEP): pass',
    'type Alias=DEEP', 'type Alias[T: DEEP]=int', 'type Alias[T=DEEP]=int',
    'match DEEP:\n case _: pass',
    'try: pass\nexcept DEEP: pass', 'try: pass\nexcept* DEEP: pass',
]]
errors=[]
completed=[]
def worker():
    try:
        for source in sources:
            try: compile(source,'thread_stack.py','exec')
            except MemoryError as e:
                assert str(e)=='Parser stack overflowed - Python source too complex to parse'
            else: raise AssertionError(source[:60])
            assert eval(compile('6*7','recovered.py','eval'))==42
            completed.append(True)
    except BaseException as e: errors.append(e)
thread=threading.Thread(target=worker)
thread.start()
thread.join()
assert errors==[],[(type(e).__name__,str(e)) for e in errors]
assert len(completed)==len(sources)
print('verified')
''', timeout=30)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
