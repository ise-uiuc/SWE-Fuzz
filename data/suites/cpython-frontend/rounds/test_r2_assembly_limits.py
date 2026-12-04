import pytest


def checked(run_cli,code,*args):
    result=run_cli(*args,'-c',code+'\nprint("verified")\n',timeout=60)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_multiple_extended_args_and_large_exception_offsets(run_cli):
    checked(run_cli,r'''
import dis
lines=['def huge(flag):',' try:','  if flag:']
lines += ['   v='+str(i) for i in range(90000)]
lines += ['  else:','   raise ValueError("empty")',' except ValueError:','  return -1',' return v']
ns={};exec(compile('\n'.join(lines),'extended.py','exec'),ns)
f=ns['huge']
assert f(True)==89999 and f(False)==-1
instructions=list(dis.get_instructions(f))
assert any(i.opname=='LOAD_CONST' and i.arg>65535 for i in instructions)
assert any(i.opname.startswith('POP_JUMP') and i.arg>65535 for i in instructions)
entries=list(dis.Bytecode(f).exception_entries)
assert any(e.target>=2**19 for e in entries)
assert all(e.start<e.end and e.target<len(f.__code__.co_code) for e in entries)
''')


@pytest.mark.parametrize('args',[(),('-X','no_debug_ranges')])
def test_large_ast_line_and_column_varints(run_cli,args):
    checked(run_cli,r'''
import ast,sys
tree=ast.parse('value=7')
for node in ast.walk(tree):
    if hasattr(node,'lineno'):
        node.lineno=100000000
        node.end_lineno=100000003
        node.col_offset=100000
        node.end_col_offset=100123
code=compile(tree,'large_positions.py','exec')
ns={};exec(code,ns)
assert ns['value']==7
positions=list(code.co_positions())
if 'no_debug_ranges' in sys._xoptions:
    assert (100000000,100000000,None,None) in positions
    assert all(a is None and b is None for _,_,a,b in positions)
else:
    assert (100000000,100000003,100000,100123) in positions
assert max(line for _,_,line in code.co_lines() if line is not None)==100000000
''',*args)


def test_dynamic_slice_augmented_assignments(run_cli):
    checked(run_cli,r'''
import dis
def modify(items,lo,hi):
    items[lo:hi] += [8,9]
    items[lo:hi] *= 2
    items[lo:hi:2] += []
    del items[lo:hi]
    return items
items=[0,1,2,3]
assert modify(items,1,3)==[0,1,2,8,9,3]
ops={i.opname for i in dis.get_instructions(modify)}
assert {'BINARY_SLICE','STORE_SLICE'}<=ops
''')


@pytest.mark.parametrize('source', ['not '*20000+'True','**'.join(['1']*20000)])
def test_parser_depth_rejection(run_cli,source):
    checked(run_cli,f'''
try: compile({source!r},'depth.py','eval')
except MemoryError as e: assert str(e)=='Parser stack overflowed - Python source too complex to parse'
else: raise AssertionError('parser depth limit ignored')
''')
