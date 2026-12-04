import pytest


def checked(run_cli, code, *args):
    result = run_cli(*args, '-c', code + '\nprint("verified")\n')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


def test_builtin_call_optimizations(run_cli):
    checked(run_cli, '''
assert all(i >= 0 for i in range(5)) is True
assert all(i > 0 for i in range(5)) is False
assert any(i > 3 for i in range(5)) is True
assert any(i > 9 for i in range(5)) is False
assert tuple(i*2 for i in range(3)) == (0,2,4)
assert list(i*2 for i in range(3)) == [0,2,4]
assert set(i%2 for i in range(3)) == {0,1}
assert frozenset(i%2 for i in range(3)) == frozenset({0,1})
assert frozenset({1,2,3}) == frozenset([1,2,3])
assert frozenset({i for i in range(3)}) == frozenset([0,1,2])
assert sum(i for i in range(3)) == 3
def shadow():
    all = lambda it: tuple(it)
    any = lambda it: list(it)
    frozenset = lambda it: sorted(it)
    return all(i for i in range(2)), any(i for i in range(2)), frozenset({2,1})
assert shadow() == ((0,1),[0,1],[1,2])
class C:
    @staticmethod
    def f(*args, **kw): return args, kw
c=C()
assert c.f(1,2,a=3) == ((1,2),{'a':3})
assert c.f(*[1],*[2],a=3,**{'b':4}) == ((1,2),{'a':3,'b':4})
assert (lambda *a,**k:(a,k))(*range(2),**{'x':1},**{'y':2}) == ((0,1),{'x':1,'y':2})
''')


def test_constant_folding_limits_and_failures(run_cli):
    checked(run_cli, r'''
expressions = [
 ('4+5',9),('4-5',-1),('4*5',20),('4/5',.8),('4//5',0),('4%5',4),
 ('4**5',1024),('4<<5',128),('128>>5',4),('4|5',5),('4^5',1),('4&5',4),
 ('~4',-5),('-4',-4),('+4',4),('not 4',False),('not 0',True),
 ('"abc"[1]','b'),('b"abc"[1]',98),('(1,2)[0]',1),('"abc"[1:]', 'bc'),
 ('"%s" % "x"', 'x'),('b"%s" % b"x"', b'x'),
 ('2**130',2**130),('1<<200',1<<200),('0<<200',0),('0**5',0),('2**-1',.5),
 ('(1<<100)*(1<<100)',1<<200),('0*(1<<100)',0),
 ('"x"*4097','x'*4097),('4097*b"x"',b'x'*4097),
 ('"x"*-1',''),('0*"x"',''),('5000*""',''),
 ('(1,)*257',(1,)*257),('257*(1,)',(1,)*257),('() * 5000',()),
 ('(((1,)*16,)*16,)*16',(((1,)*16,)*16,)*16),
 ('(1,2,3)',(1,2,3)),('[]',[]),('{}',{}),('set()',set()),
 ('[1,2,3]',[1,2,3]),('{1,2,3}',{1,2,3}),('1 in [1,2]',True),
 ('1 not in {2,3}',True),('(1,2) in [(1,2),(3,4)]',True),
]
for source,expected in expressions:
    assert eval(compile(source,'fold','eval')) == expected, source
for source,error in [('1/0',ZeroDivisionError),('1//0',ZeroDivisionError),('1%0',ZeroDivisionError),('1<<-1',ValueError),('2**(1<<100)',None),('"a"[3]',IndexError),('1+"a"',TypeError),('1@2',TypeError)]:
    code = compile(source,'unfolded','eval')
    if error is None: continue
    try: eval(code)
    except error: pass
    else: raise AssertionError(source)
''')


def test_large_code_and_exception_tables(run_cli):
    checked(run_cli, r'''
import dis
lines = ['def huge(flag):'] + [f'    v{i} = {i+300}' for i in range(300)]
lines += ['    try:', '        if flag:'] + [f'            v{i} += 1' for i in range(300)]
lines += ['        else:', '            raise ValueError("v")', '    except ValueError:', '        return -1', '    finally:', '        flag = False', '    return v0 + v299']
ns = {}; exec(compile('\n'.join(lines), 'huge.py', 'exec'),ns)
f = ns['huge']
assert f(True) == 901 and f(False) == -1
assert f.__code__.co_nlocals == 301
assert any(i.opname == 'EXTENDED_ARG' for i in dis.get_instructions(f))
assert len(list(dis.Bytecode(f).exception_entries)) >= 4
assert all(start < end and target < len(f.__code__.co_code) for start,end,target,depth,lasti in dis.Bytecode(f).exception_entries)
params = ','.join('a'+str(i) for i in range(280))
ns={}; exec('def many('+params+'):\n return a0+a279\n',ns)
assert ns['many'](*range(280)) == 279
names = ','.join('x'+str(i) for i in range(300))
ns={}; exec('def unpack(seq):\n '+names+'=seq\n return x299\n',ns)
assert ns['unpack'](range(300)) == 299
''')


@pytest.mark.parametrize('args', [(), ('-X','no_debug_ranges')])
def test_line_table_and_missing_ast_end_positions(run_cli, args):
    checked(run_cli, r'''
import ast, dis, sys
source = 'def f():\n    a = (\n        1\n        + 2\n    )\n' + '\n'*80 + '    b = '+ ' '*300 + 'a + 4\n    return b\n'
ns={}; exec(compile(source,'positions.py','exec'),ns)
f=ns['f']; assert f() == 7
assert max(line for start,end,line in f.__code__.co_lines() if line is not None) == 87
positions=list(f.__code__.co_positions())
if sys._xoptions.get('no_debug_ranges',False):
    assert all(col is None and end_col is None for _,_,col,end_col in positions)
else:
    assert any(col is not None and col > 300 for _,_,col,_ in positions)
    assert any(start != end for start,end,_,_ in positions if start is not None)
tree=ast.parse('def g():\n return 9\n')
for node in ast.walk(tree):
    if hasattr(node,'end_lineno'): node.end_lineno=None; node.end_col_offset=None
ns={}; exec(compile(tree,'no_end','exec'),ns); assert ns['g']() == 9
assert all(a<b for a,b,_ in ns['g'].__code__.co_lines())
''', *args)


def test_control_flow_cleanup_and_unbound_variables(run_cli):
    checked(run_cli, '''
from contextlib import nullcontext
def f(flag):
    if flag: x=1
    try: return x
    except UnboundLocalError: return -1
assert f(True)==1 and f(False)==-1
def deletion():
    x=1
    del x
    try: return x
    except UnboundLocalError: return 2
assert deletion()==2
def cleanup():
    for i in range(2):
        with nullcontext(1) as x:
            try:
                if not i: continue
                return x
            finally: x+=1
assert cleanup()==1
def reraising():
    try:
        try: 1/0
        except ZeroDivisionError: raise
    except ZeroDivisionError: return 3
assert reraising()==3
def overwrite():
    try: return 1
    finally: return 2
assert overwrite()==2
def star(flag):
    try:
        if flag: raise ExceptionGroup('e',[ValueError(),TypeError()])
    except* ValueError: flag=2
    except* TypeError: flag+=3
    else: flag=7
    finally: flag+=1
    return flag
assert star(True)==6 and star(False)==8
''', '-W', 'ignore::SyntaxWarning')


def test_annotation_scopes_and_type_defaults(run_cli):
    checked(run_cli, '''
import annotationlib, typing, asyncio
type Alias = dict[str,int]
type A[T=int, *Ts=*tuple[int,str], **P=[int,str]] = tuple[T,*Ts]
assert Alias.__value__ == dict[str,int]
assert A.__type_params__[0].__default__ is int
assert A.__type_params__[1].__default__.__origin__ is tuple
assert A.__type_params__[1].__default__.__args__ == (int,str)
assert A.__type_params__[1].__default__.__unpacked__ is True
assert A.__type_params__[2].__default__ == [int,str]
def make():
    n=3
    def f[T](x:T=n,*,y:T=n+1)->T: return x+y
    async def a[T](x:T=n,*,y:T=n+2)->T:
        "doc"
        return x+y
    class C[__T]:
        z=9
        type Local[U] = tuple[__T,U,z]
    return f,a,C
f,a,C=make()
assert f()==7 and asyncio.run(a())==8
assert f.__annotations__ == {'x':f.__type_params__[0],'y':f.__type_params__[0],'return':f.__type_params__[0]}
assert C.Local.__value__.__args__[2] == 9
class Simple:
    local=int
    x: local
    def method(self, x: local)->local: return x
assert Simple.__annotations__ == {'x':int}
assert Simple.method.__annotations__ == {'x':int,'return':int}
def undefined(x: Unknown) -> Unknown: return x
assert annotationlib.get_annotations(undefined, format=annotationlib.Format.STRING) == {'x':'Unknown','return':'Unknown'}
''')


def test_future_annotations_and_barry_parser_flag(run_cli):
    checked(run_cli, '''
from __future__ import annotations
import __future__, ast
x: Missing
def f(a: Missing, *args: int, **kwargs: str)->list[Missing]: pass
assert f.__annotations__ == {'a':'Missing','args':'int','kwargs':'str','return':'list[Missing]'}
assert __annotations__ == {'x':'Missing'}
assert eval(compile('1 <> 2', 'barry', 'eval', __future__.barry_as_FLUFL.compiler_flag)) is True
try: compile('1 != 2','barry','eval',__future__.barry_as_FLUFL.compiler_flag)
except SyntaxError as e: assert e.msg == "with Barry as BDFL, use '<>' instead of '!='"
else: raise AssertionError
''')


def test_lazy_imports(run_cli):
    checked(run_cli, '''
lazy import math
lazy import collections.abc as abc
lazy from math import sqrt as root
assert math.factorial(5)==120 and root(9)==3
assert isinstance([],abc.Sequence)
''')
