"""Compiler-stage callbacks report exact errors through a CLI process."""

import pytest


@pytest.mark.parametrize('jump', ['TO_BOOL', 'POP_JUMP_IF_TRUE', 'POP_JUMP_IF_FALSE', 'JUMP_IF_TRUE', 'JUMP_IF_FALSE'])
def test_cfg_truth_callback_exception(run_cli, jump):
    result = run_cli('-c', rf'''
import opcode, _testinternalcapi as capi
class Bad:
    def __bool__(self): raise RuntimeError('truth callback failed')
seq=capi.new_instruction_sequence()
def add(name,arg=0): seq.addop(opcode.opmap[name],arg,1,0,1,1)
add('LOAD_CONST')
kind={jump!r}
if kind=='TO_BOOL':
    add(kind)
    add('RETURN_VALUE')
else:
    target=seq.new_label()
    add(kind,target)
    if kind.startswith('POP_'): add('LOAD_CONST',1)
    add('RETURN_VALUE')
    seq.use_label(target)
    if kind.startswith('POP_'): add('LOAD_CONST',1)
    add('RETURN_VALUE')
try: capi.optimize_cfg(seq,[Bad(),42],0)
except RuntimeError as e: assert str(e)=='truth callback failed'
else: raise AssertionError('truth error lost')
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('operation', ['add', 'negative', 'positive', 'invert'])
def test_folded_result_hash_callback_exception(run_cli, operation):
    result = run_cli('-c', rf'''
import opcode, _testinternalcapi as capi
class BadHash:
    def __hash__(self): raise RuntimeError('folded constant cannot be hashed')
class Operand:
    def __add__(self,other): return BadHash()
    def __neg__(self): return BadHash()
    def __pos__(self): return BadHash()
    def __invert__(self): return BadHash()
seq=capi.new_instruction_sequence()
def add(name,arg=0): seq.addop(opcode.opmap[name],arg,1,0,1,1)
add('LOAD_CONST')
kind={operation!r}
if kind=='add':
    add('LOAD_CONST',1)
    add('BINARY_OP',next(i for i,(name,_) in enumerate(opcode._nb_ops) if name=='NB_ADD'))
elif kind=='positive': add('CALL_INTRINSIC_1',5)
else: add('UNARY_NEGATIVE' if kind=='negative' else 'UNARY_INVERT')
add('RETURN_VALUE')
try: capi.optimize_cfg(seq,[Operand(),42],0)
except RuntimeError as e: assert str(e)=='folded constant cannot be hashed'
else: raise AssertionError('constant insertion error lost')
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


def test_cfg_negative_constant_index(run_cli):
    result = run_cli('-c', r'''
import opcode, _testinternalcapi as capi
seq=capi.new_instruction_sequence()
seq.addop(opcode.opmap['LOAD_CONST'],-1,9,0,9,1)
seq.addop(opcode.opmap['RETURN_VALUE'],0,9,0,9,1)
try: capi.optimize_cfg(seq,[42],0)
except ValueError as e: assert str(e)=='LOAD_CONST index -1 is out of range for consts (len=1)'
else: raise AssertionError('negative index accepted')
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
