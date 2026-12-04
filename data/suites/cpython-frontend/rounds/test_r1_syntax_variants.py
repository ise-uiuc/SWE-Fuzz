import pytest


def verify(run_cli, source):
    result = run_cli('-c', source + '\nprint("verified")\n')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


def test_parameter_grammar_variants(run_cli):
    verify(run_cli, r'''
import ast
for params,posonly,regular,defaults,vararg,kwarg in [
    ('',0,0,0,None,None), ('a',0,1,0,None,None), ('a=1',0,1,1,None,None),
    ('a,b=2',0,2,1,None,None), ('a,/',1,0,0,None,None), ('a=1,/',1,0,1,None,None),
    ('a,/,b',1,1,0,None,None), ('a,/,b=2',1,1,1,None,None),
    ('a=1,/,b=2',1,1,2,None,None), ('a,b=2,/,c=3',2,1,2,None,None),
    ('*args',0,0,0,'args',None), ('**kw',0,0,0,None,'kw'),
    ('a,*args',0,1,0,'args',None), ('a,/,*args,**kw',1,0,0,'args','kw'),
    ('a=1,*args,x,y=2,**kw',0,1,1,'args','kw'), ('*,x,y=2',0,0,0,None,None),
    ('a,/,b=2,*,x,y=3,**kw',1,1,1,None,'kw'),
]:
    for source in ['def f('+params+'): pass', 'lambda '+params+': None']:
        tree=ast.parse(source)
        node=tree.body[0] if source.startswith('def') else tree.body[0].value
        a=node.args
        assert (len(a.posonlyargs),len(a.args),len(a.defaults),a.vararg.arg if a.vararg else None,a.kwarg.arg if a.kwarg else None)==(posonly,regular,defaults,vararg,kwarg)
        compile(tree,'params','exec')
source = 'def f(\n a, # type: int\n b=1, # type: str\n /,\n c=2, # type: float\n *args, # type: tuple\n d=3, # type: int\n **kwargs # type: dict\n):\n # type: (...) -> str\n return str(a)\n'
tree=ast.parse(source,type_comments=True)
args=tree.body[0].args
assert [a.type_comment for a in args.posonlyargs+args.args+[args.vararg]+args.kwonlyargs+[args.kwarg]]==['int','str','float','tuple','int','dict']
assert tree.body[0].type_comment=='(...) -> str'
compile(tree,'types','exec')
''')


def test_augassign_attributes_slices_and_matrix(run_cli):
    verify(run_cli, '''
class Number:
    def __init__(self,v): self.v=v
    def __matmul__(self,other): return Number(self.v+other.v)
    def __imatmul__(self,other): self.v+=other.v; return self
class Holder: pass
h=Holder(); h.n=Number(2); h.n @= Number(3)
assert h.n.v==5 and (Number(1) @ Number(4)).v==5
h.x=3; h.x+=2; h.x*=2; assert h.x==10
del h.x; assert not hasattr(h,'x')
l=[1,2,3]; l[0]+=4; l[1:]+= [4]; l[:2]*=2
assert l==[5,2,5,2,3,4]
del l[1:4]; assert l==[5,3,4]
d={}; d[1,2]=3; d[1,2]+=4; assert d[1,2]==7; del d[1,2]
assert not d
n=Number(2); n @=Number(6); assert n.v==8
def closures():
    n=3
    def f():
        nonlocal n
        n+=4
        return n
    return f
assert closures()()==7
''')


def test_boolean_jump_shapes(run_cli):
    verify(run_cli, r'''
import itertools
expressions=['a and b and c','a or b or c','not (a and (b or c))','(a if b else c)','-(a if b else c)','a < b <= c','a != b > c','a is b is not c','a == b >= c','a in [b] not in [[c]]']
for expr in expressions:
    source='def f(a,b,c):\n if '+expr+': return 1\n else: return 0\n'
    ns={}; exec(source,ns)
    source2='def g(a,b,c):\n return [x for x in range(2) if '+expr+']\n'
    exec(source2,ns)
    for a,b,c in itertools.product([0,1,2],repeat=3):
        expected=bool(eval(expr,{},dict(a=a,b=b,c=c)))
        assert ns['f'](a,b,c)==int(expected)
        assert ns['g'](a,b,c)==([0,1] if expected else [])
def constants():
    if False: return 0
    elif 0: return 1
    elif True: return 2
    return 3
assert constants()==2
''')


def test_pattern_shapes_and_value_keys(run_cli):
    verify(run_cli, '''
class Values: key='k'; n=8
class C:
    __match_args__=('a','b')
    def __init__(self,a=0,b=0): self.a=a; self.b=b
def f(x):
    match x:
        case False: return 'false'
        case 'text': return 'text'
        case b'bytes': return 'bytes'
        case -1-2j: return 'complex'
        case -1.5: return 'float'
        case Values.n: return 'value'
        case C(a=1,b=2): return 'keywords'
        case C(1): return 'one'
        case C(): return 'empty'
        case (1,2,*_): return 'sequence'
        case [*start,3]: return start
        case {Values.key: v}: return v
        case {'a': v,'b': w, **rest}: return v,w,rest
        case {}: return 'mapping'
        case _: return 'other'
cases=[(False,'false'),('text','text'),(b'bytes','bytes'),(-1-2j,'complex'),(-1.5,'float'),(8,'value'),(C(1,2),'keywords'),(C(1,0),'one'),(C(),'empty'),([1,2,4],'sequence'),([0,1,3],[0,1]),({'k':9},9),({'a':1,'b':2,'c':3},(1,2,{'c':3})),({},'mapping'),(None,'other')]
for x,expected in cases: assert f(x)==expected
def g(x):
    match x:
        case [a,b] | (a,b): return a+b
        case {'x': [a,*b]}: return a,b
assert g([1,2])==3 and g({'x':[1,2,3]})==(1,[2,3])
''')


def test_async_cleanup_variants(run_cli):
    verify(run_cli, '''
import asyncio
log=[]
class CM:
    async def __aenter__(self): log.append(1); return 7
    async def __aexit__(self,*exc): log.append(2); return True
async def gen():
    yield 1
    yield 2
async def returns():
    async with (CM() as a, CM() as b,):
        return a+b
async def flow():
    async for x in gen():
        async with CM():
            if x==1: continue
            break
    async with CM():
        raise ValueError('suppressed')
    async with CM(): pass
    return all(x async for x in gen())
async def main():
    assert await returns()==14
    g=await flow()
    assert [x async for x in g]==[1,2]
try:
    asyncio.run(main())
except TypeError as e:
    assert str(e)=="'async_generator' object is not iterable"
    assert log==[1,1,2,2,1,2,1,2,1,2,1,2]
else: raise AssertionError('all must reject an async generator')
''')


def test_parenthesized_with_and_exception_forms(run_cli):
    verify(run_cli, r'''
from contextlib import nullcontext
with (nullcontext(1) as a, nullcontext(2) as b,):
    assert a+b==3
with nullcontext(): pass
try: raise ValueError('x')
except ValueError, TypeError: caught=True
assert caught
try: pass
except (ValueError,): raise AssertionError
else: caught=False
assert not caught
try:
    raise ExceptionGroup('e',[ValueError('v')])
except* ValueError,TypeError:
    caught=True
assert caught
''')


def test_big_literals_and_unpacking(run_cli):
    verify(run_cli, r'''
for expression,expected in [
    ('['+','.join(str(i) for i in range(100))+']',list(range(100))),
    ('{'+','.join(str(i) for i in range(100))+'}',set(range(100))),
    ('{'+','.join(f'{i}:{i+1}' for i in range(100))+'}',{i:i+1 for i in range(100)}),
    ('('+','.join(str(i) for i in range(100))+')',tuple(range(100))),
    ('[0,*a,4,*a]',[0,1,2,4,1,2]),
    ('(0,*a,4,*a)',(0,1,2,4,1,2)),
    ('{0,*a,4,*a}',{0,1,2,4}),
]:
    assert eval(compile(expression,'literal','eval'),{'a':[1,2]})==expected
ns={}; exec('[x,*y,z]=range(5)',ns); assert (ns['x'],ns['y'],ns['z'])==(0,[1,2,3],4)
''')


@pytest.mark.parametrize('source,message', [
    ('*x=range(2)', 'starred assignment target must be in a list or tuple'),
    ('x,*y,*z=range(3)', 'multiple starred expressions in assignment'),
    ('*x', "can't use starred expression here"),
    ('def f():\n '+','.join('x'+str(i) for i in range(256))+',*rest=range(260)', 'too many expressions in star-unpacking assignment'),
])
def test_compiler_target_errors(run_cli, source, message):
    result = run_cli('-c', f'''try: compile({source!r}, 'targets.py','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('invalid target compiled')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == message + '\n'
    assert result.stderr == ''
