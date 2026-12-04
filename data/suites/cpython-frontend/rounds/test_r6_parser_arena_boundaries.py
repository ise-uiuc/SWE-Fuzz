"""Move small parser actions across the arena's block-allocation boundaries."""

import pytest


@pytest.mark.parametrize('operator,kind', [
    ('+=','Add'), ('-=','Sub'), ('*=','Mult'), ('@=','MatMult'),
    ('/=','Div'), ('%=','Mod'), ('&=','BitAnd'), ('|=','BitOr'),
    ('^=','BitXor'), ('<<=','LShift'), ('>>=','RShift'),
    ('**=','Pow'), ('//=','FloorDiv'),
])
def test_augmented_operator_ast_allocation_recovery(run_cli, tmp_path, operator, kind):
    result = run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
for name_nodes in range(1,17):
    # A gathered list allocates both its tail sequence and its full sequence.
    padding=(5-4*name_nodes)%9
    width=(8192-184-104*padding-56*name_nodes)//72
    source='pass\n'*padding+'['+','.join(['0']*width)+']\nx '+{operator!r}+' 1\n'
    for offset in range(1400):
        try: tree=_testcapi.call_with_nomemory(offset,offset+1,compile,
                    source,'operator_arena.py','exec',ast.PyCF_ONLY_AST)
        except MemoryError as e: assert str(e)==''
        else:
            assert len(tree.body)==padding+2
            assert [item.value for item in tree.body[padding].value.elts]==[0]*width
            node=tree.body[-1]
            assert isinstance(node,ast.AugAssign)
            assert (node.target.id,type(node.op).__name__,node.value.value,node.lineno)==('x',{kind!r},1,padding+2)
    tree=compile(source,'operator_arena.py','exec',ast.PyCF_ONLY_AST)
    assert type(tree.body[-1].op).__name__=={kind!r}
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=90)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
