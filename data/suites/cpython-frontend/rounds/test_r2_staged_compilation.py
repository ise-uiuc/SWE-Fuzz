"""Use Python's callable compiler stages from a normal -c process."""

import pytest


def checked(run_cli, code):
    result=run_cli('-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_compiler_codegen_modes(run_cli):
    checked(run_cli,r'''
import ast, _testinternalcapi as capi, opcode
for optimize in [-1,0,1,2]:
    source='"doc"\nx=1+2\n'
    seq,metadata=capi.compiler_codegen(ast.parse(source),'stages.py',optimize)
    assert (metadata['argcount'],metadata['posonlyargcount'],metadata['kwonlyargcount'])==(0,0,0)
    assert seq.get_nested()==[]
    assert ('doc' in metadata['consts'])==(optimize!=2)
    assert 'BINARY_OP' in [opcode.opname[i[0]] for i in seq.get_instructions()]
    optimized=capi.optimize_cfg(seq,metadata['consts'],0)
    assert 'BINARY_OP' not in [opcode.opname[i[0]] for i in optimized.get_instructions()]
seq,metadata=capi.compiler_codegen(ast.parse('x=2',mode='single'),'single.py',0,2)
assert any(opcode.opname[i[0]]=='STORE_NAME' for i in seq.get_instructions())
''')


@pytest.mark.parametrize('expression,expected', [
    ('1+2',3), ('1000*3',3000), ('1000//3',333), ('1000%3',1),
    ('1000/4',250.0), ('2**10',1024), ('1000<<2',4000), ('1000>>2',250),
    ('1000|7',1007), ('1000&7',0), ('1000^7',1007),
    ('(1,2,3)',(1,2,3)), ('[1,2,3]',[1,2,3]), ('{1,2,3}',{1,2,3}),
    ('1 if 0 else 300',300), ('1<2<3',True), ('"abc"+"def"','abcdef'),
])
def test_codegen_optimize_assemble_evaluation(run_cli,expression,expected):
    checked(run_cli,f'''
import ast, _testinternalcapi as capi
seq,meta=capi.compiler_codegen(ast.parse({expression!r},mode='eval'),'pipeline.py',0,1)
seq=capi.optimize_cfg(seq,meta['consts'],0)
metadata=dict(name='<module>',qualname='<module>',consts={{(type(v),v):i for i,v in enumerate(meta['consts'])}},
              names={{}},varnames={{}},cellvars={{}},freevars={{}},fasthidden=None,
              argcount=0,posonlyargcount=0,kwonlyargcount=0,firstlineno=1)
code=capi.assemble_code_object('pipeline.py',seq,metadata)
assert eval(code)=={expected!r}
assert (code.co_filename,code.co_name,code.co_argcount)==('pipeline.py','<module>',0)
''')


def test_compiler_stage_errors(run_cli):
    checked(run_cli,r'''
import ast, _testinternalcapi as capi
def rejected(call,kind,message):
    try: call()
    except kind as e: assert str(e)==message,(type(e),str(e))
    else: raise AssertionError('invalid compiler input accepted')
rejected(lambda:capi.compiler_codegen(1,'bad',0),TypeError,'expected an AST')
rejected(lambda:capi.optimize_cfg([],[],0),ValueError,'expected an instruction sequence')
rejected(lambda:capi.optimize_cfg(capi.new_instruction_sequence(),(),0),TypeError,'consts must be a list')
tree=ast.fix_missing_locations(ast.Module(body=[ast.Expr(ast.Constant([]))],type_ignores=[]))
rejected(lambda:capi.compiler_codegen(tree,'bad',0),TypeError,'got an invalid type in Constant: list')
rejected(lambda:capi.compiler_codegen(ast.parse('break'),'bad',0),SyntaxError,"'break' outside loop (bad, line 1)")
rejected(lambda:capi.compiler_codegen(ast.parse('nonlocal x'),'bad',0),SyntaxError,'nonlocal declaration not allowed at module level (bad, line 1)')
meta=dict(name='<module>',qualname='<module>',consts={},names={},varnames={},cellvars={},freevars={},
          fasthidden=None,argcount=0,posonlyargcount=0,kwonlyargcount=0,firstlineno=1)
rejected(lambda:capi.assemble_code_object('bad',[],meta),TypeError,'expected an instruction sequence')
''')


def test_docstring_cleaning_edges(run_cli):
    checked(run_cli,r'''
import _testinternalcapi as capi
for doc,expected in [('', ''),('   ',''),('abc','abc'),('  abc','abc'),
    ('  abc\n    def\n      ghi\n','abc\ndef\n  ghi\n'),
    ('\n\n    abc\n  \n    def\n\n','\n\nabc\n\ndef\n\n'),
    ('\tfirst\n\tsecond','first\nsecond'),('é\n    😀','é\n😀'),
    ('\n    \n','\n    \n'),('a\n b\n\nc','a\n b\n\nc')]:
    assert capi.compiler_cleandoc(doc)==expected,(doc,capi.compiler_cleandoc(doc))
try: capi.compiler_cleandoc('\ud800')
except UnicodeEncodeError as e: assert e.reason=='surrogates not allowed'
else: raise AssertionError('surrogate docstring accepted')
''')


def test_cfg_validation_errors(run_cli):
    checked(run_cli,r'''
import _testinternalcapi as capi,opcode
for instructions,consts,message in [
    ([('POP_TOP',0),('RETURN_VALUE',0)],[],'Invalid CFG, stack underflow at line 9'),
    ([('LOAD_CONST',5),('RETURN_VALUE',0)],[],'LOAD_CONST index 5 is out of range for consts (len=0)'),
    ([('LOAD_CONST',0),('RETURN_VALUE',0)],[],'LOAD_CONST index 0 is out of range for consts (len=0)'),
]:
    seq=capi.new_instruction_sequence()
    for name,arg in instructions: seq.addop(opcode.opmap[name],arg,9,0,9,1)
    try: capi.optimize_cfg(seq,consts,0)
    except ValueError as e: assert str(e)==message
    else: raise AssertionError('invalid CFG accepted')
''')
