"""Run real source files through the interpreter's file compilation entry point."""

import pytest


@pytest.mark.parametrize('data,expected', [
    (b'answer=6*7\n',42),
    (b'answer=6*7',42),
    (b'# one comment\nanswer=6*7\n',42),
    (b'\xef\xbb\xbf# comment\nanswer=6*7\n',42),
    (b'\xef\xbb\xbfanswer=6*7\n',42),
    (b'# coding: latin-1\nanswer="\xe9"\n','é'),
    (b'# first\n# coding: shift_jis\nanswer="\x82\xa0"','あ'),
    (b'# coding: utf-7\nanswer="+AOk-"\n','é'),
    (b'#'+b'x'*20000+b'\nanswer=6*7',42),
    (b'# coding: latin-1\nanswer="'+b'\xe9'*17000+b'"','é'*17000),
],ids=['newline','no-newline','comment','bom-comment','bom-code','latin1','shift-jis','utf7','long-comment','long-latin1'])
def test_file_compilation_allocation_recovery(run_cli,tmp_path,data,expected):
    (tmp_path/'input.py').write_bytes(data)
    result=run_cli('-c',rf'''
import _testcapi,resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
warm={{}}
assert _testcapi.run_file('input.py',257,warm) is None
assert warm['answer']=={expected!r}
errors=successes=0
# Allocation zero is the wrapper's filename decoding, which prints and clears
# its error before the source reader is entered.
for offset in range(1,950):
    ns={{}}
    try: value=_testcapi.call_with_nomemory(offset,offset+1,_testcapi.run_file,'input.py',257,ns)
    except MemoryError as e:
        assert str(e)==''
        errors+=1
    else:
        assert value is None
        assert ns['answer']=={expected!r}
        successes+=1
assert errors>0 and successes>0,(errors,successes)
ns={{}}
assert _testcapi.run_file('input.py',257,ns) is None
assert ns['answer']=={expected!r}
print('verified')
''',cwd=tmp_path,timeout=60)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('name',['test_tokenizer_source','test_tokenizer_source_discard'])
def test_native_source_buffer_invariants(run_cli,name):
    result=run_cli('-c',f'''
import _testinternalcapi
assert getattr(_testinternalcapi,{name!r})() is None
assert eval(compile('6*7','source_buffer.py','eval'))==42
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
