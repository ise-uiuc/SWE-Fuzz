"""Exercise allocation recovery in the callable compilation stages."""

import pytest


@pytest.mark.parametrize('expression,expected', [
    ('6*7', 42), ('(1,2,3)', (1,2,3)), ('[1,2,3]', [1,2,3]),
    ('{1,2,3}', {1,2,3}), ('{1:2,3:4}', {1:2,3:4}),
    ('"é"*3', 'ééé'), ('1<2<3', True), ('7 if True else 8', 7),
    ('(1,2,3)[1]', 2), ('not (0 or 0)', True),
])
def test_compiler_stages_recover_from_allocation_failure(run_cli, tmp_path, expression, expected):
    result = run_cli('-c', f'''
import ast, opcode, resource, _testcapi, _testinternalcapi as capi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
tree=ast.parse({expression!r},mode='eval')
seq,meta=capi.compiler_codegen(tree,'stages.py',0,1)
original=seq.get_instructions()
def metadata(consts):
    return dict(name='<module>',qualname='<module>',
        consts={{(type(v),v):i for i,v in enumerate(consts)}},
        names={{}},varnames={{}},cellvars={{}},freevars={{}},fasthidden=None,
        argcount=0,posonlyargcount=0,kwonlyargcount=0,firstlineno=1)
for offset in range(600):
    try: result=_testcapi.call_with_nomemory(offset,offset+1,capi.compiler_codegen,tree,'stages.py',0,1)
    except MemoryError as e: assert str(e)==''
    else:
        newseq,newmeta=result
        assert newseq.get_instructions()==original
        assert newmeta==meta
    consts=meta['consts'].copy()
    try: optimized=_testcapi.call_with_nomemory(offset,offset+1,capi.optimize_cfg,seq,consts,0)
    except MemoryError as e: assert str(e)==''
    else:
        code=capi.assemble_code_object('stages.py',optimized,metadata(consts))
        assert eval(code)=={expected!r}
consts=meta['consts'].copy()
optimized=capi.optimize_cfg(seq,consts,0)
assembly_meta=metadata(consts)
# The wrapper reads twelve metadata keys before entering the assembler.
for offset in range(20,250):
    try: code=_testcapi.call_with_nomemory(offset,offset+1,capi.assemble_code_object,'stages.py',optimized,assembly_meta)
    except MemoryError as e: assert str(e)==''
    else:
        assert (code.co_filename,code.co_argcount)==('stages.py',0)
        assert eval(code)=={expected!r}
assert eval(capi.assemble_code_object('stages.py',optimized,assembly_meta))=={expected!r}
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
