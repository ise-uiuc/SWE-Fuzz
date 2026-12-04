"""Check observable results of compiler cleanup and optimization paths."""

import pytest


def checked(run_cli, code, *args):
    result=run_cli(*args,'-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_builtin_generator_call_shapes(run_cli):
    checked(run_cli, r'''
import builtins
cases=[('all',True,False),('any',False,True),('tuple',(),(0,1)),
       ('list',[],[0,1]),('set',set(),{0,1}),('frozenset',frozenset(),frozenset({0,1}))]
for name,empty,full in cases:
    source='def f(seq):\n return '+name+'(x for x in seq)\n'
    ns={};exec(compile(source,'builtin.py','exec'),ns)
    assert ns['f']([])==empty and ns['f']([0,1])==full
    ns[name]=lambda gen: ('shadowed',tuple(gen))
    assert ns['f']([2,3])==('shadowed',(2,3))
    ns[name]=getattr(builtins,name)
    assert ns['f']([])==empty
def frozen(s): return frozenset({x*x for x in s})
def frozen_literal(): return frozenset({1,2,3})
assert frozen([2,3,2])==frozenset({4,9})
assert frozen_literal()==frozenset({1,2,3})
def custom(gen): return tuple(gen)
assert custom(x for x in [1,2])==(1,2)
def positional_only(*args,**kwargs): return args,kwargs
assert positional_only(*(x for x in [1,2]),v=3)==((1,2),{'v':3})
''')


def test_async_for_returns_and_context_cleanup(run_cli):
    checked(run_cli, r'''
import asyncio
events=[]
class CM:
    def __init__(self,name): self.name=name
    async def __aenter__(self): events.append(('enter',self.name)); return self.name
    async def __aexit__(self,t,v,tb): events.append(('exit',self.name,t.__name__ if t else None)); return False
async def gen():
    for x in range(3): yield x
async def f():
    async for x in gen():
        try:
            async with CM('a') as a, CM('b'):
                if x==0: continue
                return x,a
        finally: events.append(('finally',x))
    else: return None
async def g():
    async for x in gen():
        async with CM('c'):
            break
    else: raise AssertionError('unexpected else')
    return x
async def main():
    assert await f()==(1,'a')
    assert await g()==0
    async for x in gen():
        return x+10
assert asyncio.run(main())==10
assert events==[('enter','a'),('enter','b'),('exit','b',None),('exit','a',None),('finally',0),
               ('enter','a'),('enter','b'),('exit','b',None),('exit','a',None),('finally',1),
               ('enter','c'),('exit','c',None)]
''')


def test_named_and_bare_handler_return_cleanup(run_cli):
    checked(run_cli, r'''
def named():
    try: raise ValueError('v')
    except ValueError as e: return str(e)
def bare():
    try: raise TypeError('t')
    except: return 8
def typed():
    try: raise TypeError('t')
    except TypeError: return 9
def loop():
    out=[]
    for x in range(3):
        try:
            try: return 10+x
            finally:
                if x==0: continue
                if x==1: break
        finally: out.append(x)
    return out
assert named()=='v' and bare()==8 and typed()==9 and loop()==[0,1]
''','-W','ignore::SyntaxWarning')


def test_exception_group_handler_unwinding(run_cli):
    checked(run_cli, r'''
events=[]
def handle():
    try:
        try: raise ExceptionGroup('root',[ValueError('a'),TypeError('b'),KeyError('c')])
        except* ValueError as e:
            events.append(('value',len(e.exceptions)))
            raise RuntimeError('replacement') from None
        except* TypeError:
            events.append(('type',1))
            raise
        finally: events.append(('finally',1))
    except ExceptionGroup as e:
        assert len(e.exceptions)==2
        assert type(e.exceptions[0]) is RuntimeError
        assert str(e.exceptions[0])=='replacement'
        rest=e.exceptions[1]
        assert rest.message=='root'
        assert [type(x) for x in rest.exceptions]==[TypeError,KeyError]
handle()
assert events==[('value',1),('type',1),('finally',1)]
def no_exception():
    try: pass
    except* ValueError: raise AssertionError
    else: return 7
assert no_exception()==7
''')


@pytest.mark.parametrize('flag', [(),('-O',),('-OO',)])
def test_large_local_uninitialized_tracking(run_cli,flag):
    checked(run_cli, r'''
import dis
params=','.join('a'+str(i) for i in range(80))
lines=['def f('+params+', flag=False):']
lines += ['    x'+str(i)+'='+str(i) for i in range(80)]
lines += ['    if flag: late=7','    del x79','    try: return late',
          '    except UnboundLocalError: pass','    try: return x79',
          '    except UnboundLocalError: return a79+x78']
ns={};exec(compile('\n'.join(lines),'manylocals.py','exec'),ns)
f=ns['f']
assert f(*range(80))==157 and f(*range(80),flag=True)==7
assert f.__code__.co_nlocals==162
assert 'LOAD_FAST_CHECK' in {i.opname for i in dis.get_instructions(f)}
def closure():
    x=1
    def inner():
        nonlocal x
        del x
        try: return x
        except NameError: return 9
    return inner
assert closure()()==9
''',*flag)
