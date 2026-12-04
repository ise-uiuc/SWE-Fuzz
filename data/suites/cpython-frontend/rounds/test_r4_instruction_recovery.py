"""Move instruction-buffer growth through compound compiler operations."""

import pytest


BODIES = [
    'try:\n obj()\nexcept* ValueError as error:\n obj(error)\nexcept* TypeError:\n obj()\nelse:\n obj(7)\nfinally:\n obj(8)\nreturn x',
    'try:\n obj()\nexcept ValueError as error:\n obj(error)\nexcept TypeError:\n obj()\nelse:\n obj(7)\nfinally:\n obj(8)\nreturn x',
    'with cm() as a, cm() as b, cm() as c:\n obj(a,b,c)\n return x',
    'return obj(x,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,*values,a=x,b=x,c=x,**values)',
    'if (x<obj()<7 and obj() or x if x else obj()) and not (x>obj()):\n return 7\nelse:\n return obj(x)',
    'class C:\n base=int\n value: base\n type Alias[T=int]=tuple[T,base]\n def method(self):\n  self.__private=x\n  return __class__.__name__,x\nreturn C',
    '"""   first line\n       second line\n"""\nreturn x',
    'result=[obj(i) for i in values if i for j in values if j]\nresult+=[*values]\nresult[1:3]+=values\nreturn result',
]


@pytest.mark.parametrize('body', BODIES)
def test_instruction_growth_allocation_recovery(run_cli, tmp_path, body):
    result = run_cli('-c', f'''
import ast, resource, _testcapi
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
body={body!r}
for padding in range(24):
    source='def f(x,cm,obj,values):\\n'+''.join(' '+line+'\\n' for line in ('dummy=0\\n'*padding+body).splitlines())
    baseline=compile(source,'instructions.py','exec')
    for offset in range(1400):
        try: code=_testcapi.call_with_nomemory(offset,offset+1,compile,source,'instructions.py','exec')
        except MemoryError as e: assert str(e)==''
        else:
            assert code==baseline
            assert code.co_filename=='instructions.py'
    namespace={{}}
    exec(compile('def answer(): return 42','recovered.py','exec'),namespace)
    assert namespace['answer']()==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
