"""Adjacent literals are folded with their value, kind and locations intact."""

import pytest


@pytest.mark.parametrize('source,value,kind', [
    ('u"a" "é" "😀"','aé😀','u'),
    ('"" "x" ""','x',None),
    ('"a" u"b"','ab',None),
    ('b"a" b"" b"b"',b'ab',None),
    ('b"" b""',b'',None),
    (' '.join(['"abcdefghé😀"']*70),'abcdefghé😀'*70,None),
    (' '.join(['b"abcdefgh"']*70),b'abcdefgh'*70,None),
])
def test_literal_concatenation_allocation_recovery(run_cli,tmp_path,source,value,kind):
    result=run_cli('-c',rf'''
import ast,_testcapi,resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
source={source!r}
errors=successes=0
for offset in range(1400):
    try: tree=_testcapi.call_with_nomemory(offset,offset+1,compile,source,'literals.py','eval',ast.PyCF_ONLY_AST)
    except MemoryError as e:
        assert str(e)==''
        errors+=1
    else:
        node=tree.body
        assert isinstance(node,ast.Constant)
        assert (node.value,node.kind)==({value!r},{kind!r})
        assert (node.lineno,node.end_lineno,node.col_offset,node.end_col_offset)==(1,1,0,len(source.encode()))
        successes+=1
assert errors>0 and successes>0
assert eval(compile(source,'literals.py','eval'))=={value!r}
print('verified')
''',cwd=tmp_path,timeout=60)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_dis_stack_effect_frontend_validation(run_cli):
    result=run_cli('-c',r'''
import dis,opcode
for name,arg,expected in [('LOAD_CONST',0,1),('BUILD_TUPLE',3,-2),('BUILD_MAP',2,-3),('UNPACK_SEQUENCE',3,2),('BINARY_OP',0,-1)]:
    for jump in [None,False,True]:
        assert dis.stack_effect(opcode.opmap[name],arg,jump=jump)==expected
for name,expected in [('SETUP_FINALLY',1),('SETUP_WITH',1),('SETUP_CLEANUP',2)]:
    op=opcode.opmap[name]
    assert dis.stack_effect(op,0,jump=False)==0
    assert dis.stack_effect(op,0,jump=True)==expected
    assert dis.stack_effect(op,0)==expected
for op in [-1,511,opcode._specialized_opmap['BINARY_OP_ADD_INT']]:
    try: dis.stack_effect(op,0)
    except ValueError as e: assert str(e)=='invalid opcode or oparg'
    else: raise AssertionError('unsupported opcode accepted')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
