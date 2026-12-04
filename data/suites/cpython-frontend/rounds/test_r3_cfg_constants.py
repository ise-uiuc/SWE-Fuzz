"""Run the exposed compiler stages from a Python command-line process."""

import pytest


PIPELINE = r'''
import ast, opcode, _testinternalcapi as capi
def build(source):
    seq,meta=capi.compiler_codegen(ast.parse(source,mode='eval'),'fold.py',0,1)
    seq=capi.optimize_cfg(seq,meta['consts'],0)
    instructions=[opcode.opname[i[0]] for i in seq.get_instructions()]
    metadata=dict(name='<module>',qualname='<module>',
        consts={(type(v),v):i for i,v in enumerate(meta['consts'])},
        names={},varnames={},cellvars={},freevars={},fasthidden=None,
        argcount=0,posonlyargcount=0,kwonlyargcount=0,firstlineno=1)
    return capi.assemble_code_object('fold.py',seq,metadata),instructions
'''


def checked(run_cli, body):
    result=run_cli('-c', PIPELINE+body+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('source,value', [
    ('7-2',5), ('7&3',3), ('7|8',15), ('7^3',4), ('16>>2',4),
    ('2**-2',0.25), ('0**1000',0), ('0<<1000',0), ('9<<0',9),
    ('0*999999999999999999999999999999999999999999999999999999',0),
    ('3*0',0), ('2.5*4',10.0), ('3j*2',6j),
    ('3*(1,2)',(1,2,1,2,1,2)), ('(1,2)*3',(1,2,1,2,1,2)),
    ('3*()',()), ('()*3',()), ('0*(1,2)',()),
    ('3*"ab"','ababab'), ('"ab"*3','ababab'), ('3*b"ab"',b'ababab'),
    ('b"ab"*3',b'ababab'), ('3*""',''), ('3*b""',b''),
    ('"abc"[1]','b'), ('b"abc"[1]',98), ('(10,20)[1]',20),
    ('-2.5',-2.5), ('+2.5',2.5), ('~42',-43), ('not 0',True),
    ('not ()',True), ('not "a"',False), ('not None',True),
])
def test_constant_folding_types_and_zero_cases(run_cli,source,value):
    checked(run_cli, f'''
code,ops=build({source!r})
assert eval(code)=={value!r},(ops,code.co_consts)
assert 'BINARY_OP' not in ops and 'UNARY_NEGATIVE' not in ops and 'UNARY_INVERT' not in ops,ops
''')


@pytest.mark.parametrize('source,expected', [
    ('2**130','1<<130'),
    ('(1<<100)*(1<<100)','1<<200'),
    ('1<<129','2**129'),
    ('"a"*4097','"a"*4097'), ('4097*b"a"','b"a"*4097'),
    ('(1,)*257','tuple([1]*257)'),
    ('((1,)*128,)*16','tuple([tuple([1]*128)]*16)'),
    ('-1*(1,2)','()'), ('"abc"*-2','""'), ('b"abc"*-2','b""'),
    ('"%s" % "x"','"x"'), ('b"%s" % b"x"','b"x"'),
])
def test_folding_limits_preserve_runtime_operation(run_cli,source,expected):
    checked(run_cli, f'''
code,ops=build({source!r})
assert 'BINARY_OP' in ops,ops
assert eval(code)==({expected})
''')


@pytest.mark.parametrize('source,kind,message', [
    ('1/0','ZeroDivisionError','division by zero'),
    ('1//0','ZeroDivisionError','division by zero'),
    ('1%0','ZeroDivisionError','division by zero'),
    ('0**-1','ZeroDivisionError','zero to a negative power'),
    ('1<<-1','ValueError','negative shift count'),
    ('1>>-1','ValueError','negative shift count'),
    ('"x"[2]','IndexError','string index out of range'),
    ('(1,)[2]','IndexError','tuple index out of range'),
    ('1+"x"','TypeError',"unsupported operand type(s) for +: 'int' and 'str'"),
    ('1@2','TypeError',"unsupported operand type(s) for @: 'int' and 'int'"),
    ('-"x"','TypeError',"bad operand type for unary -: 'str'"),
    ('+"x"','TypeError',"bad operand type for unary +: 'str'"),
    ('~1.5','TypeError',"bad operand type for unary ~: 'float'"),
])
def test_fold_errors_are_deferred_until_execution(run_cli,source,kind,message):
    checked(run_cli, f'''
code,ops=build({source!r})
try: eval(code)
except {kind} as e: assert str(e)=={message!r},str(e)
else: raise AssertionError('runtime error optimized away')
''')


def test_folding_large_sequence_builders_and_collection_iteration(run_cli):
    checked(run_cli,r'''
for opening,closing,expected in [('(',')',tuple(range(40))),('[',']',list(range(40))),
                                ('{','}',set(range(40)))]:
    source=opening+','.join(map(str,range(40)))+closing
    code,ops=build(source)
    assert eval(code)==expected,(source,ops)
for expression,expected in [('1 in [0,1,2]',True),('3 not in {0,1,2}',True),
                             ('1 in {0,1,2}',True),('1 not in [0,1,2]',False)]:
    code,ops=build(expression)
    assert eval(code) is expected
''')
