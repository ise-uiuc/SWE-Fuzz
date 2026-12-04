"""Incremental readers and nested string lexer states under allocation failure."""

import pytest


@pytest.mark.parametrize('encoding', [None, 'utf-8', 'utf-16', 'shift_jis'])
@pytest.mark.parametrize('shape', ['layout', 'nested', 'comments', 'long'])
def test_tokenizer_allocation_failure_recovery(run_cli, tmp_path, encoding, shape):
    source = {
        'layout': 'if True:\n\tx = (0x_f + .125e+2j) # note\n\ty="é"\n',
        'nested': 'f"{' * 20 + '7' + '}"' * 20 + '\n',
        'comments': 'f"""{(\n 1 # comment\n + 2 # another\n)=!r:>{3}}"""\n',
        'long': 'x="""' + 'a' * 20000 + '\n' + 'b' * 20000 + '"""\n',
    }[shape]
    if encoding == 'shift_jis':
        source = source.replace('é', '名前')
    chunks = source.splitlines(keepends=True)
    if encoding:
        # Encode together so utf-16 has exactly one BOM.
        chunks = [source.encode(encoding)]
    program = f'''
import ast, functools, resource, token, _testcapi, _tokenize
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
chunks={chunks!r}
kwargs={{'extra_tokens':True}}
encoding={encoding!r}
if encoding is not None: kwargs['encoding']=encoding
def factory(): return functools.partial(_tokenize.TokenizerIter,iter(chunks).__next__,**kwargs)
expected=list(factory()())
assert expected[-1][0]==token.ENDMARKER
assert [item[1] for item in expected if item[0]==token.NUMBER]=={{
    'layout':['0x_f','.125e+2j'], 'nested':['7'],
    'comments':['1','2','3'], 'long':[],
}}[{shape!r}]
if {shape!r}=='long':
    assert [item[1] for item in expected if item[0]==token.NAME]==['x']
    assert [item[1] for item in expected if item[0]==token.STRING]==['"""'+'a'*20000+'\\n'+'b'*20000+'"""']
for offset in range(350):
    create=factory()
    try: iterator=_testcapi.call_with_nomemory(offset,offset+1,create)
    except MemoryError as e: assert str(e)==''
    else: assert list(iterator)==expected
    iterator=factory()()
    try: tokens=_testcapi.call_with_nomemory(offset,offset+1,list,iterator)
    except MemoryError as e: assert str(e)==''
    else: assert tokens==expected
    del iterator
    assert list(factory()())==expected
print('verified')
'''
    path = tmp_path / 'tokenizer_recovery.py'
    path.write_text(program, encoding='utf-8')
    result = run_cli(str(path), cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
