import pytest


@pytest.mark.parametrize('source,message,offset,end', [
    (r"'\x1'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-2: truncated \xXX escape",1,6),
    (r"'\u123'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-4: truncated \uXXXX escape",1,8),
    (r"'\U00110000'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-9: illegal Unicode character",1,13),
    (r"'\N{NOT A NAME}'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-13: unknown Unicode character name",1,17),
    (r"'\Nxxx'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-1: malformed \N character escape",1,8),
    (r"b'\x1'", r'(value error) invalid \x escape at position 0',1,7),
    (r"f'\u123{1}'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-4: truncated \uXXXX escape",11,12),
    (r"t'\u123{1}'", r"(unicode error) 'unicodeescape' codec can't decode bytes in position 0-4: truncated \uXXXX escape",11,12),
])
def test_literal_decoder_error_metadata(run_cli,source,message,offset,end):
    result=run_cli('-c',f'''
try: compile({source!r},'decode.py','eval')
except SyntaxError as e:
    assert (e.msg,e.filename,e.lineno,e.offset,e.end_offset)==({message!r},'decode.py',1,{offset},{end})
else: raise AssertionError('invalid escape accepted')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('exception',['RuntimeError','MemoryError'])
def test_warning_hook_failure_survives_parser_actions(run_cli,exception):
    result=run_cli('-c',f'''
import warnings
def hook(*args,**kwargs): raise {exception}('warning hook failed')
warnings.showwarning=hook
warnings.simplefilter('always',SyntaxWarning)
for source in ["1and 2", {r'f"\{1}"'!r}, {r't"\}}"'!r}, {r"'\q'"!r}]:
    try: compile(source,'hook.py','eval')
    except {exception} as e: assert str(e)=='warning hook failed',str(e)
    else: raise AssertionError('warning hook failure swallowed')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_syntax_error_precedes_later_unclosed_formatted_literal(run_cli):
    result=run_cli('-c',r'''
cases=[('x + ;\nf"{1', 'invalid syntax',1),
       ('(\n1 + ;\n',"'(' was never closed",1),
       ('x + ;\n"unterminated','unterminated string literal (detected at line 2)',2)]
for source,message,line in cases:
    try: compile(source,'precedence.py','exec')
    except SyntaxError as e: assert (e.msg,e.lineno)==(message,line),(source,e.msg,e.lineno)
    else: raise AssertionError(source)
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
