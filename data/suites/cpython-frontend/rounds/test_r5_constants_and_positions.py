"""Constants supplied through ASTs and unusual but valid debug ranges."""

import pytest


@pytest.mark.parametrize('shape', ['set', 'nested_set', 'tuple_set', 'empty_set', 'mixed', 'tuple'])
def test_recursive_constant_merging_and_interning_recovery(run_cli, tmp_path, shape):
    result = run_cli('-c', rf'''
import ast, sys, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
pinned=[sys.intern('r5_constant_name_'+str(i)) for i in range(6)]
def fresh(i): return ''.join(['r5_constant_name_',str(i)])
def constant():
    names=[fresh(i) for i in range(6)]
    return {{
        'set':frozenset(names),
        'nested_set':frozenset([frozenset(names[:3]),frozenset(names[3:])]),
        'tuple_set':(frozenset(names),tuple(names),frozenset(names[:3])),
        'empty_set':(frozenset(),frozenset(),()),
        'mixed':frozenset([None,Ellipsis,7,2.5,3j,*names]),
        'tuple':(tuple(names),tuple(names),((fresh(0),fresh(1)),)),
    }}[{shape!r}]
expected=constant()
def verify(value):
    assert value==expected
    def walk(item):
        if isinstance(item,str):
            assert item is pinned[int(item.rsplit('_',1)[1])]
        elif isinstance(item,(tuple,frozenset)):
            for child in item: walk(child)
    walk(value)
for offset in range(500):
    tree=ast.fix_missing_locations(ast.Expression(ast.Constant(constant())))
    try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,tree,'constants.py','eval')
    except MemoryError as e: assert str(e)==''
    else: verify(eval(code))
    verify(eval(compile(tree,'constants.py','eval')))
print('verified')
''', cwd=tmp_path, timeout=30)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('context', ['load', 'store', 'delete', 'super'])
@pytest.mark.parametrize('columns', [1, 40])
def test_multiline_attribute_ast_locations(run_cli, context, columns):
    result = run_cli('-c', rf'''
import ast, dis
context={context!r}
source={{'load':'result=obj.long_attribute', 'store':'obj.long_attribute=42',
        'delete':'del obj.long_attribute',
        'super':'class C(Base):\n def f(self): return super().long_attribute'}}[context]
tree=ast.parse(source)
attr=next(node for node in ast.walk(tree) if isinstance(node,ast.Attribute))
attr.end_lineno=attr.lineno+1
attr.end_col_offset={columns}
code=compile(tree,'positions.py','exec')
ns={{}}
class Base: long_attribute=42
class Obj:
    def __init__(self): self.long_attribute=42
ns.update(obj=Obj(),Base=Base)
exec(code,ns)
if context=='load': assert ns['result']==42
elif context=='store': assert ns['obj'].long_attribute==42
elif context=='delete': assert 'long_attribute' not in vars(ns['obj'])
else:
    assert ns['C']().f()==42
    code=ns['C'].f.__code__
instruction=next(i for i in dis.get_instructions(code) if 'ATTR' in i.opname)
line=attr.end_lineno
expected=(line,line,None,None) if {columns}<len('long_attribute') else (line,line,{columns}-len('long_attribute'),{columns})
if context=='super': expected=(attr.lineno,attr.end_lineno,attr.col_offset,{columns})
assert tuple(instruction.positions)==expected,(instruction,expected)
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
