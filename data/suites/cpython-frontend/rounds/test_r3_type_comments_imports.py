import pytest


def checked(run_cli, code):
    result=run_cli('-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_parameter_type_comment_grammar_alternatives(run_cli):
    checked(run_cli,r'''
import ast
for async_prefix in ['', 'async ']:
    for trailing in ['', ',']:
        for param in ['x','x=1','*args','**kw','*,x','*,x=1','*args: *tuple[int,str]']:
            source=async_prefix+'def f(\n '+param+trailing+' # type: Custom\n):\n pass\n'
            tree=ast.parse(source,type_comments=True)
            f=tree.body[0]
            args=f.args
            node=args.kwarg if '**' in param else args.vararg if param.startswith('*args') else args.kwonlyargs[0] if param.startswith('*,') else args.args[0]
            assert node.type_comment=='Custom',(source,ast.dump(tree))
            assert node.arg==('kw' if '**' in param else 'args' if param.startswith('*args') else 'x')
            compile(tree,'comments.py','exec')
source="""def f(
 a, # type: int
 b=1, # type: str
 /,
 c=2, # type: bytes
 *args, # type: tuple
 d, # type: bool
 e=3, # type: float
 **kw # type: object
): # type: (...) -> None
 pass
"""
tree=ast.parse(source,type_comments=True)
args=tree.body[0].args
assert [p.type_comment for p in args.posonlyargs+args.args+[args.vararg]+args.kwonlyargs+[args.kwarg]]==['int','str','bytes','tuple','bool','float','object']
assert tree.body[0].type_comment=='(...) -> None'
compile(tree,'all_comments.py','exec')
for source in ['def f(*, # type: int\n x): pass','def f(*, #type: int\n x): pass']:
    try: ast.parse(source,type_comments=True)
    except SyntaxError as e: assert e.msg=='bare * has associated type comment',e.msg
    else: raise AssertionError('bare star comment accepted')
''')


def test_type_ignore_array_growth_and_marker_boundaries(run_cli):
    checked(run_cli,r'''
import ast
tags=['','[assignment]','_suffix','!why','[é]',' ignored']
source='\n'.join('# type: ignore'+tags[i%len(tags)] for i in range(50))+'\nx=1\n'
tree=ast.parse(source,type_comments=True)
assert [(i.lineno,i.tag) for i in tree.type_ignores]==[(i+1,tags[i%len(tags)]) for i in range(50)]
ns={};exec(compile(tree,'ignores.py','exec'),ns);assert ns['x']==1
for comment in ['#type: int','# type:\tint','#\ttype: int','# type:   int']:
    assert ast.parse('x=1 '+comment,type_comments=True).body[0].type_comment=='int'
for marker in ['ignore123','ignored','ignoreé']:
    tree=ast.parse('x=1 # type: '+marker,type_comments=True)
    assert tree.type_ignores==[]
    assert tree.body[0].type_comment==marker
''')


@pytest.mark.parametrize('prefix',['','lazy '])
def test_relative_import_dot_token_sequences(run_cli,prefix):
    checked(run_cli,f'''
import ast,dis
for dots,level in [('.',1),('..',2),('...',3),('....',4),('.....',5),('......',6),('. ... .',5)]:
    for module in ['', 'child.grandchild']:
        for names in ['x','x as y','(x, y as z,)']:
            source={prefix!r}+'from '+dots+module+' import '+names
            tree=ast.parse(source)
            node=tree.body[0]
            assert node.level==level and node.module==(module or None),(source,ast.dump(tree))
            assert [(n.name,n.asname) for n in node.names]==([('x',None),('y','z')] if names.startswith('(') else [('x','y' if ' as ' in names else None)])
            code=compile(tree,'relative.py','exec')
            assert any(i.opname=='IMPORT_NAME' for i in dis.get_instructions(code)),source
''')


def test_execute_package_relative_imports_from_module_cli(run_cli,tmp_path):
    package=tmp_path/'samplepkg'
    leaf=package/'one'/'two'
    leaf.mkdir(parents=True)
    for directory in [package,package/'one',leaf]:
        (directory/'__init__.py').write_text('',encoding='utf-8')
    (package/'shared.py').write_text('value=7\n',encoding='utf-8')
    (package/'one'/'up.py').write_text('value=11\n',encoding='utf-8')
    (leaf/'sibling.py').write_text('value=13\n',encoding='utf-8')
    (leaf/'entry.py').write_text('''from . import sibling
from ..up import value as up
from ...shared import (value as shared,)
lazy from ... import shared as delayed
assert (sibling.value,up,shared,delayed.value)==(13,11,7,7)
print(sibling.value+up+shared+delayed.value)
''',encoding='utf-8')
    result=run_cli('-B','-m','samplepkg.one.two.entry',cwd=tmp_path)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'38\n',''),result.stderr
