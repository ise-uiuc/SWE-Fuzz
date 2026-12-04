import pytest


WARNING_CASES=[]
for expression,typename in [
    ('1','int'),('1.5','float'),('1j','complex'),('None','NoneType'),('...','ellipsis'),
    ('"a"','str'),('b"a"','bytes'),('(1,2)','tuple'),('[1,2]','list'),
    ('{1:2}','dict'),('{1,2}','set'),('[x for x in []]','list'),
    ('{x for x in []}','set'),('{x:x for x in []}','dict'),
    ('(x for x in [])','generator'),('f"{1}"','str'),('t"{1}"','string.templatelib.Template'),
]:
    WARNING_CASES.append(('('+expression+')()', f"'{typename}' object is not callable; perhaps you missed a comma?"))
for expression,typename in [('None','NoneType'),('...','ellipsis'),('1','int'),('1.2','float'),('1j','complex'),('{1}','set'),('{x for x in []}','set'),('(x for x in [])','generator'),('(lambda:1)','function'),('t"{1}"','string.templatelib.Template')]:
    WARNING_CASES.append(('('+expression+')[0]', f"'{typename}' object is not subscriptable; perhaps you missed a comma?"))
for expression,typename in [('"x"','str'),('b"x"','bytes'),('(1,2)','tuple'),('[1,2]','list'),('[x for x in []]','list'),('f"{1}"','str')]:
    for index,index_type in [('1.5','float'),('"x"','str'),('()','tuple'),('[]','list'),('{}','dict'),('set()','set')]:
        if index=='set()': continue  # A call's result type cannot be inferred.
        WARNING_CASES.append(('('+expression+')['+index+']', f'{typename} indices must be integers or slices, not {index_type}; perhaps you missed a comma?'))
WARNING_CASES += [('def f():\n try: pass\n finally: return', "'return' in a 'finally' block"),
                 ('while 1:\n try: pass\n finally: break', "'break' in a 'finally' block"),
                 ('while 1:\n try: pass\n finally: continue', "'continue' in a 'finally' block")]


@pytest.mark.parametrize('source,message',WARNING_CASES)
def test_compiler_warnings_promoted_to_errors(run_cli,source,message):
    result=run_cli('-W','error::SyntaxWarning','-c',f'''try: compile({source!r},'warning.py','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('warning not raised')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout==message+'\n'
    assert result.stderr==''


@pytest.mark.parametrize('expression,label',[
    ('(lambda:1)','lambda'),('f()','function call'),('(a and b)','expression'),
    ('(a+b)','expression'),('(-a)','expression'),('(x for x in [])','generator expression'),
    ('[x for x in []]','list comprehension'),('{x for x in []}','set comprehension'),
    ('{x:x for x in []}','dict comprehension'),('{}','dict literal'),('{1}','set display'),
    ('f"{1}"','f-string expression'),('t"{1}"','t-string expression'),
    ('...','ellipsis'),('(a<b)','comparison'),('(a if b else c)','conditional expression'),
    ('(a:=1)','named expression'),
])
def test_invalid_augmented_expression_names(run_cli,expression,label):
    result=run_cli('-c',f'''try: compile({(expression+' += 1')!r},'badtarget','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('bad target accepted')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout==f"'{label}' is an illegal expression for augmented assignment\n"
    assert result.stderr==''


def test_ast_constants_locations_and_interpolation(run_cli):
    result=run_cli('-c',r'''
import ast, dis, marshal
values=[None,True,False,Ellipsis,0,256,-1,-0.0,0j,complex(-0.,-0.),(1,'interned_name',(2,3)),frozenset({'interned_name','another_name'})]
for value in values:
    tree=ast.fix_missing_locations(ast.Expression(ast.Constant(value)))
    code=compile(tree,'constant','eval')
    assert eval(code)==value
    assert eval(marshal.loads(marshal.dumps(code)))==value
for kind in [ast.FormattedValue,ast.Interpolation]:
    for conversion in [-1,ord('s'),ord('r'),ord('a')]:
        kwargs=dict(value=ast.Constant('é'),conversion=conversion,format_spec=None)
        if kind is ast.Interpolation: kwargs['str']='label'
        tree=ast.fix_missing_locations(ast.Expression(kind(**kwargs)))
        value=eval(compile(tree,'format','eval'))
        if kind is ast.FormattedValue:
            expected='é' if conversion in [-1,ord('s')] else ("'é'" if conversion==ord('r') else "'\\xe9'")
            assert value==expected
        else:
            assert value.value=='é' and value.expression=='label'
            assert value.conversion==({-1:None,ord('s'):'s',ord('r'):'r',ord('a'):'a'}[conversion])
    kwargs=dict(value=ast.Constant(1),conversion=120,format_spec=None)
    if kind is ast.Interpolation: kwargs['str']='1'
    tree=ast.fix_missing_locations(ast.Expression(kind(**kwargs)))
    try: compile(tree,'badconversion','eval')
    except SystemError as e: assert str(e)=='Unrecognized conversion character 120'
    else: raise AssertionError('invalid AST conversion accepted')
tree=ast.parse('def f():\n x=1\n y=2\n return x+y\n')
for i,node in enumerate(tree.body[0].body):
    ast.increment_lineno(node, 100-i*20)
ns={};exec(compile(tree,'backwards','exec'),ns)
assert ns['f']()==3
assert any(b is not None and a is not None and b<a for a,b in zip([p[0] for p in ns['f'].__code__.co_positions()],[p[0] for p in ns['f'].__code__.co_positions()][1:]))
source='f"'+''.join('a{'+str(i)+'}' for i in range(100))+'"'
assert eval(compile(source,'large_f','eval'))==''.join('a'+str(i) for i in range(100))
for source,strings,conversions in [('t""',('',),[]),('t"a"',('a',),[]),('t"{1!s}{2!a}"',('','',''),['s','a']),('t"a" t"b"',('ab',),[])]:
    tpl=eval(source)
    assert tpl.strings==strings
    assert [i.conversion for i in tpl.interpolations]==conversions
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


def test_codeop_incomplete_and_single_input(run_cli):
    result=run_cli('-c',r'''
import codeop, ast
for text in ['if True:', 'def f():', 'x=(', 'x="""', 'if True:\n pass']:
    assert codeop.compile_command(text) is None,text
for text in ['', '# comment', '\n', 'x=1', 'if True:\n pass\n']:
    code=codeop.compile_command(text)
    assert code is not None,text
    exec(code,{})
for text in ['x=1\ny=2', 'x=1\n# comment\ny=2']:
    try: compile(text,'single','single')
    except SyntaxError as e: assert e.msg=='multiple statements found while compiling a single statement'
    else: raise AssertionError(text)
for text in ['if True:\n', 'x=(', 'x="""']:
    try: compile(text,'incomplete','single',codeop.PyCF_ALLOW_INCOMPLETE_INPUT|codeop.PyCF_DONT_IMPLY_DEDENT)
    except SyntaxError as e: assert e.msg=='incomplete input',e.msg
    else: raise AssertionError(text)
compiler=codeop.CommandCompiler()
exec(compiler('from __future__ import annotations'),{})
ns={};exec(compiler('def f(x: Missing): pass\n'),ns)
assert ns['f'].__annotations__=={'x':'Missing'}
for optimize in [0,1,2]:
    tree=compile('"doc"\nassert True\nx=3','ast','exec',ast.PyCF_ONLY_AST|ast.PyCF_OPTIMIZED_AST,optimize=optimize)
    assert isinstance(tree,ast.Module)
    ns={};exec(compile(tree,'ast','exec',optimize=optimize),ns);assert ns['x']==3
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''
