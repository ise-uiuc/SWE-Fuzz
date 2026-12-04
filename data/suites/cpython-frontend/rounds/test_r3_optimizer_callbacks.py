import pytest


def checked(run_cli,code):
    result=run_cli('-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('error',['KeyboardInterrupt','RuntimeError'])
def test_cfg_constant_operator_callback_exceptions(run_cli,error):
    checked(run_cli,f'''
import _testinternalcapi as capi,opcode
def fail(*args): raise {error}('fold callback failed')
class Constant:
    __add__=__sub__=__mul__=__truediv__=__floordiv__=__mod__=fail
    __pow__=__lshift__=__rshift__=__or__=__xor__=__and__=__getitem__=fail
    __neg__=__invert__=__pos__=__bool__=fail
    __hash__=object.__hash__
def optimize(operations,consts):
    seq=capi.new_instruction_sequence()
    for name,arg in operations+[('RETURN_VALUE',0)]:
        seq.addop(opcode.opmap[name],arg,1,0,1,1)
    return capi.optimize_cfg(seq,consts,0)
binary_names=['NB_ADD','NB_SUBTRACT','NB_MULTIPLY','NB_TRUE_DIVIDE','NB_FLOOR_DIVIDE',
              'NB_REMAINDER','NB_POWER','NB_LSHIFT','NB_RSHIFT','NB_OR','NB_XOR','NB_AND','NB_SUBSCR']
operations=[([('LOAD_CONST',0),('LOAD_CONST',1),('BINARY_OP',next(i for i,(name,symbol) in enumerate(opcode._nb_ops) if name==nb))],nb) for nb in binary_names]
operations += [([('LOAD_CONST',0),(name,arg)],name) for name,arg in
               [('UNARY_NEGATIVE',0),('UNARY_INVERT',0),('UNARY_NOT',0),('CALL_INTRINSIC_1',5)]]
for ops,label in operations:
    try: seq=optimize(ops,[Constant(),1])
    except {error} as e:
        assert {error!r}=='KeyboardInterrupt',label
        assert str(e)=='fold callback failed'
    else:
        assert {error!r}=='RuntimeError',label
        assert opcode.opmap[ops[-1][0]] in [i[0] for i in seq.get_instructions()],label
''')


def test_unary_invert_bool_preserves_runtime_warning(run_cli):
    checked(run_cli,r'''
import _testinternalcapi as capi,opcode,warnings
seq=capi.new_instruction_sequence()
for name,arg in [('LOAD_CONST',0),('UNARY_INVERT',0),('RETURN_VALUE',0)]:
    seq.addop(opcode.opmap[name],arg,1,0,1,1)
optimized=capi.optimize_cfg(seq,[True],0)
assert opcode.opmap['UNARY_INVERT'] in [i[0] for i in optimized.get_instructions()]
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always',DeprecationWarning)
    assert ~True==-2
assert [str(w.message) for w in caught]==["Bitwise inversion '~' on bool is deprecated and will be removed in Python 3.16. This returns the bitwise inversion of the underlying int object and is usually not what you expect from negating a bool. Use the 'not' operator for boolean negation or ~int(x) if you really want the bitwise inversion of the underlying int."]
''')


@pytest.mark.parametrize('field',['names','varnames','cellvars','freevars'])
def test_assembly_rejects_noninteger_metadata_offsets(run_cli,field):
    checked(run_cli,f'''
import _testinternalcapi as capi,opcode
seq=capi.new_instruction_sequence()
seq.addop(opcode.opmap['LOAD_CONST'],0,1,0,1,1)
seq.addop(opcode.opmap['RETURN_VALUE'],0,1,0,1,1)
metadata=dict(name='<module>',qualname='<module>',consts={{(int,7):0}},names={{}},
    varnames={{}},cellvars={{}},freevars={{}},fasthidden=None,
    argcount=0,posonlyargcount=0,kwonlyargcount=0,firstlineno=1)
metadata[{field!r}]={{'x':'bad'}}
try: capi.assemble_code_object('metadata.py',seq,metadata)
except TypeError as e: assert str(e)=={'an integer is required' if field=='names' else "'str' object cannot be interpreted as an integer"!r},str(e)
else: raise AssertionError('invalid metadata offset accepted')
''')
