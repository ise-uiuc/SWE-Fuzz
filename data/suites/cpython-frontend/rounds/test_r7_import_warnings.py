"""Relative imports of a module named lazy retain their warning and AST."""

import pytest


@pytest.mark.parametrize('dots', ['.', '..', '...', '....', '......'])
@pytest.mark.parametrize('space', [' ', '\t', '  '])
def test_relative_lazy_module_warning(run_cli, dots, space):
    result = run_cli('-c', f'''
import ast, warnings
source={'from '+dots+space+'lazy import value as item'!r}
message={("'from "+dots+" lazy import' is the same as 'from "+dots+"lazy import'; did you mean 'lazy from "+dots+" import'?")!r}
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always', SyntaxWarning)
    tree=ast.parse(source, filename='relative_lazy.py')
assert [(type(w.message), str(w.message), w.filename, w.lineno) for w in caught]==[(SyntaxWarning,message,'relative_lazy.py',1)]
node=tree.body[0]
assert (node.module,node.level,node.is_lazy)==('lazy',{len(dots)},False)
assert [(a.name,a.asname) for a in node.names]==[('value','item')]
with warnings.catch_warnings():
    warnings.simplefilter('error', SyntaxWarning)
    try: compile(source,'relative_lazy.py','exec')
    except SyntaxError as e:
        assert (e.msg,e.filename,e.lineno,e.offset,e.end_offset)==(message,'relative_lazy.py',1,{5+len(dots)+len(space)+1},{5+len(dots)+len(space)+5})
    else: raise AssertionError('relative import warning was lost')
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always', SyntaxWarning)
    for source in [{('from '+dots+'lazy import value')!r},{('lazy from '+dots+' import value')!r},{('lazy from '+dots+' lazy import value')!r}]:
        compile(source,'quiet.py','exec')
assert caught==[]
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_relative_lazy_warning_second_pass_and_continuation(run_cli):
    result=run_cli('-c', r'''
import ast,warnings
message="'from . lazy import' is the same as 'from .lazy import'; did you mean 'lazy from . import'?"
for source,line in [('from . lazy import x\nif: pass',1),('from .\\\n lazy import x',2)]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always',SyntaxWarning)
        if line==1:
            try: ast.parse(source)
            except SyntaxError as e: assert (e.msg,e.lineno,e.offset)==('invalid syntax',2,3)
            else: raise AssertionError('invalid conditional compiled')
        else:
            node=ast.parse(source).body[0]
            assert (node.module,node.level,node.lineno,node.end_lineno)==('lazy',1,1,2)
    assert [(str(w.message),w.lineno) for w in caught]==[(message,line)]
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_future_import_changes_remaining_tokenization(run_cli):
    result=run_cli('-c', r'''
import ast
source='from __future__ import barry_as_FLUFL, annotations\ndef f(x:Missing): return x<>2'
tree=ast.parse(source)
assert isinstance(tree.body[1].body[0].value.ops[0],ast.NotEq)
ns={}
exec(compile(source,'barry.py','exec'),ns)
assert ns['f'](1) is True and ns['f'](2) is False
assert ns['f'].__annotations__=={'x':'Missing'}
for source,message,line,start,end in [
    ('lazy from __future__ import annotations','lazy from __future__ import is not allowed',1,1,5),
    ('from __future__ import barry_as_FLUFL\nx=1!=2',"with Barry as BDFL, use '<>' instead of '!='",2,4,6),
]:
    try: compile(source,'future.py','exec')
    except SyntaxError as e: assert (e.msg,e.filename,e.lineno,e.offset,e.end_offset)==(message,'future.py',line,start,end)
    else: raise AssertionError('invalid future import or operator compiled')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_relative_import_warning_allocation_recovery(run_cli, tmp_path):
    result = run_cli('-c', r'''
import _testcapi, ast, resource, warnings
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
source='from ... lazy import item'
message="'from ... lazy import' is the same as 'from ...lazy import'; did you mean 'lazy from ... import'?"
with warnings.catch_warnings():
    warnings.simplefilter('error',SyntaxWarning)
    errors=diagnostics=0
    for offset in range(750):
        try: _testcapi.call_with_nomemory(offset,offset+1,compile,source,'relative_lazy.py','exec')
        except MemoryError as e:
            assert str(e)==''
            errors+=1
        except SyntaxError as e:
            assert (e.msg,e.filename,e.lineno,e.offset,e.end_offset)==(message,'relative_lazy.py',1,10,14)
            diagnostics+=1
        else: raise AssertionError('expected import warning')
assert errors>0 and diagnostics>0
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''',cwd=tmp_path)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
