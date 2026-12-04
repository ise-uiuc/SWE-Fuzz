import pytest


CASES=[
 ('f(x=1 for x in [])',"invalid syntax. Maybe you meant '==' or ':=' instead of '='?"),
 ('f(0,x=1 for x in [])',"invalid syntax. Maybe you meant '==' or ':=' instead of '='?"),
 ('f(0,x for x in [])','Generator expression must be parenthesized'),
 ('f(x for x in [],y for y in [])','Generator expression must be parenthesized'),
 ('f(0,*x for x in [])','Generator expression must be parenthesized'),
 ('f(x for x in [] if True,)','Generator expression must be parenthesized'),
 ('f(0,x=,)','expected argument value expression'),
 ('f(0,**x,*y)','iterable argument unpacking follows keyword argument unpacking'),
 ('f(x=1,*y,**z,*w)','iterable argument unpacking follows keyword argument unpacking'),
 ('f(*)','Invalid star expression'),
 ('(* for x in [])','Invalid star expression'),
 ('if a=1: pass',"invalid syntax. Maybe you meant '==' or ':=' instead of '='?"),
 ('if a+b=1: pass',"cannot assign to expression here. Maybe you meant '==' instead of '='?"),
 ('async with x,: pass',"the last 'with' item has a trailing comma"),
 ('try: pass\nexcept ValueError as e\n pass',"expected ':'"),
 ('try: pass\nexcept* ValueError as e\n pass',"expected ':'"),
 ('class C[T]\n pass',"expected ':'"),
]
for params,message in [
 ('a=1,/,b','parameter without a default follows parameter with a default'),
 ('a=1,/,b,/','/ may appear only once'),
 ('a,b=1,/,c','parameter without a default follows parameter with a default'),
 ('a,b=1,/,c=2,d','invalid syntax'),
 ('a,/,*,b,/','/ must be ahead of *'),
 ('a=1,/,*args,b,/','/ must be ahead of *'),
 ('a=1,/*args','expected comma between / and *'),
 ('*,**kw','named parameters must follow bare *'),
 ('*,','named parameters must follow bare *'),
 ('*,x,*args','* may appear only once'),
 ('a,*args,x=1,*more','* may appear only once'),
]:
    CASES.append(('def f('+params+'): pass',message))
    CASES.append(('lambda '+params+': 1',message))
CASES.extend((source,'invalid syntax') for source in [
 'def f(,): pass','def f(a:): pass','def f(a: int,b:): pass',
 'def f(*args: *): pass','def f(*args:): pass','def f(**kw:): pass',
 'lambda ,: 1','lambda a,:','f(**)','{**}','[*]','{*}',
 'match x:\n case C(,): pass','match x:\n case {1:}: pass',
 'match x:\n case {**rest,1:}: pass','match x:\n case C(x=): pass',
 'match x:\n case [a, | b]: pass','match x:\n case a as: pass',
 'match x:\n case 1 + : pass','match x:\n case 1 - : pass',
 'match x:\n case {1+: a}: pass','match x:\n case {a.: x}: pass',
 '[x for x in [] if y=1]',
])


@pytest.mark.parametrize('source,message',CASES)
def test_additional_second_pass_diagnostics(run_cli,source,message):
    result=run_cli('-c',f'''
try: compile({source!r},'diagnostic.py','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('invalid grammar accepted')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,message+'\n',''),result.stderr


def test_starred_parameter_annotations_and_trailing_commas(run_cli):
    result=run_cli('-c',r'''
import typing,ast
def f(*args: *tuple[int,str]): return args
assert f(1,'a')==(1,'a')
annotation=f.__annotations__['args']
assert (annotation.__origin__,annotation.__args__,annotation.__unpacked__)==(tuple,(int,str),True)
def g[*Ts](*args: *Ts): return args
assert g(1,'a')==(1,'a')
assert g.__annotations__=={'args':typing.Unpack[g.__type_params__[0]]}
def h(a:int=1,/,b:str='s',*args: *tuple[int,str],x:int=3,**kw:float): return a,b,args,x,kw
assert h(2,'q',4,'t',x=5,z=1.5)==(2,'q',(4,'t'),5,{'z':1.5})
for parameters in ['a,','a=1,','a,/,','a=1,/,','*args,','*,x,','**kw,','a,/,*args,**kw,']:
    for src in ['def f('+parameters+'): pass','lambda '+parameters+': 1']:
        tree=ast.parse(src)
        node=tree.body[0] if src.startswith('def') else tree.body[0].value
        assert node.args.kwarg.arg=='kw' if '**kw' in parameters else node.args.kwarg is None
        compile(tree,'trailing.py','exec')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
