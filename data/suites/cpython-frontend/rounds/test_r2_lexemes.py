import pytest


@pytest.mark.parametrize('literal,kind', [
    ('0x1','hexadecimal'),('0o1','octal'),('0b1','binary'),
    ('1','decimal'),('1.0','decimal'),('1j','imaginary'),
])
def test_number_adjacent_keyword_and_identifier_diagnostics(run_cli,literal,kind):
    code=f'''
for suffix in ['and 2','else 2','for x in []','if x else 2','in []','is None','or 2','not in []',
               'andx','el','fox','ox','ix','nx','_']:
    source={literal!r}+suffix
    try: compile(source,'adjacent.py','eval')
    except SyntaxError as e: assert e.msg=={'invalid '+kind+' literal'!r}, (source,e.msg)
    else: raise AssertionError('adjacent keyword accepted without warning')
print('verified')
'''
    result=run_cli('-W','error::SyntaxWarning','-c',code)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_tokenize_permissive_numbers_and_bad_characters(run_cli):
    result=run_cli('-c',r'''
import tokenize,io,token
for literal in ['01','0_1','0x1','0o1','0b1','1.0','1j']:
    for suffix in ['and','else','for','if','in','is','or','not']:
        tokens=list(tokenize.generate_tokens(io.StringIO(literal+' '+suffix+'\n').readline))
        assert tokens[0].type==token.NUMBER and tokens[0].string==literal
        assert tokens[1].type==token.NAME and tokens[1].string==suffix
for text in ['$', '?', '`', 'a€', 'a\u200b']:
    tokens=list(tokenize.generate_tokens(io.StringIO(text+'\n').readline))
    assert tokens[-1].type==token.ENDMARKER
    assert ''.join(t.string for t in tokens[:-2])==text
    assert tokens[-2].type==token.NEWLINE
try: list(tokenize.generate_tokens(io.StringIO('\x01\n').readline))
except tokenize.TokenError as e: assert e.args==('invalid non-printable character U+0001',(1,1))
else: raise AssertionError('control character accepted')
print('verified')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_interactive_blank_and_unicode_lines(run_cli):
    result=run_cli('-q','-i',stdin='# comment\n   # comment\n\nα = 3\nif True:\n    α += 4\n    # comment\n\nprint(α)\n')
    assert result.exit_code==0 and result.stdout=='7\n'
    assert result.stderr=='>>> >>> >>> >>> >>> ... ... ... >>> >>> \n'


def test_interactive_continuation_and_carriage_return(run_cli):
    result=run_cli('-q','-i',stdin='value=(\n  1+\n  2\n)\nprint(value)\r\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'3\n','>>> ... ... ... >>> >>> \n')


def test_long_token_offsets_and_multiline_string_growth(run_cli,tmp_path):
    identifier='a'*10000
    source=identifier+' = '+repr('é'*20000)+'\n'+'text="""\n'+'\n'.join('😀'*100 for _ in range(100))+'\n"""\n'
    source+='print(len('+identifier+'),len(text.splitlines()),len(text.splitlines()[1]))\n'
    path=tmp_path/'long.py'
    path.write_text(source,encoding='utf-8')
    result=run_cli(str(path))
    assert (result.exit_code,result.stdout,result.stderr)==(0,'20000 101 100\n','')
