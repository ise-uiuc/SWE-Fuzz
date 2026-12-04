"""Small operator actions must report failed parser arena growth."""

import pytest


@pytest.mark.parametrize('operator,kind', [
    ('+=','Add'), ('-=','Sub'), ('*=','Mult'), ('@=','MatMult'),
    ('/=','Div'), ('%=','Mod'), ('&=','BitAnd'), ('|=','BitOr'),
    ('^=','BitXor'), ('<<=','LShift'), ('>>=','RShift'),
    ('**=','Pow'), ('//=','FloorDiv'),
])
def test_operator_at_parser_arena_growth(run_cli, tmp_path, operator, kind):
    result=run_cli('-c', rf'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
errors=diagnostics=0
for width in [967-4*m for m in range(15)]:
    source='['+','.join(['0']*width)+']\nx '+{operator!r}+' ;\n'
    for offset in range(200,670):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,source,'arena_growth.py','exec')
        except MemoryError as e:
            assert str(e)==''
            errors+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno)==('invalid syntax','arena_growth.py',2)
            diagnostics+=1
        else: raise AssertionError('missing operand accepted')
tree=ast.parse('x '+{operator!r}+' 1')
node=tree.body[0]
assert (node.target.id,type(node.op).__name__,node.value.value)==('x',{kind!r},1)
assert errors>0 and diagnostics>0,(errors,diagnostics)
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''',cwd=tmp_path,timeout=180)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
