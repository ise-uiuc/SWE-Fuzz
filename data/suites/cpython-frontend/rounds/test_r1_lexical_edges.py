import pytest


@pytest.mark.parametrize('data', [
    b'\x80',b'\xc0\x80',b'\xc1\xbf',b'\xc2 ',b'\xc2\xc0',
    b'\xe0\x80\x80',b'\xe0\xa0 ',b'\xed\xa0\x80',b'\xed\xbf\xbf',
    b'\xe1\x80 ',b'\xf0\x80\x80\x80',b'\xf0\x90\x80 ',
    b'\xf4\x90\x80\x80',b'\xf4\x8f\xc0\xbf',b'\xf5\x80\x80\x80',b'\xff',
])
def test_invalid_utf8_sources(run_cli, tmp_path, data):
    path=tmp_path/'utf8.py'
    path.write_bytes(b'pass\n# '+data+b'\n')
    result=run_cli(str(path))
    assert result.exit_code==1
    assert result.stdout==''
    assert result.stderr.splitlines()[-1] == f"SyntaxError: Non-UTF-8 code starting with '\\x{data[0]:02x}' in file {path} on line 2, but no encoding declared; see https://peps.python.org/pep-0263/ for details"


@pytest.mark.parametrize('text', ['é','ࠀ','퟿','𐀀','😀','\U0010ffff'])
def test_valid_utf8_in_source(run_cli, tmp_path, text):
    path=tmp_path/'unicode.py'
    path.write_text('print(ascii('+repr(text)+'))\n',encoding='utf-8')
    result=run_cli(str(path))
    assert (result.exit_code,result.stdout,result.stderr)==(0,ascii(text)+'\n','')


STRINGS = []
for prefix in ('f','t'):
    for content,msg in [
        ('{1;}', "expecting '=', or '!', or ':', or '}'"),
        ('{1! r}', 'conversion type must come right after the exclamation mark'),
        ('{1= ! r}', 'conversion type must come right after the exclamation mark'),
        ('{1)}', "unmatched ')'"),
        ('{1]}', "unmatched ']'"),
        ('{1:{2:{3:{4}}}}', 'expressions nested too deeply'),
        ('{1:\n}', f'newlines are not allowed in format specifiers for single quoted {prefix}-strings'),
        ('{1', "expecting '}'"),
        ('}', "single '}' is not allowed"),
        ('text}', "single '}' is not allowed"),
    ]:
        # Actual newlines are deliberately retained for the format-spec error.
        STRINGS.append((prefix+"'"+content+"'", f'{prefix}-string: {msg}'))
    STRINGS += [(prefix+"'abc",f'unterminated {prefix}-string literal (detected at line 1)'),
                (prefix+"'''abc",f'unterminated triple-quoted {prefix}-string literal (detected at line 1)'),
                (prefix+"'''{\n1'''",f"{prefix}-string: expecting '}}' to close '{{' on line 1")]
STRINGS += [("'abc\\'",'unterminated string literal (detected at line 1); perhaps you escaped the end quote?'),
            ("'abc\n",'unterminated string literal (detected at line 1)'),
            ("'''abc\n",'unterminated triple-quoted string literal (detected at line 1)')]


@pytest.mark.parametrize('source,message', STRINGS)
def test_string_error_positions(run_cli, source, message):
    result=run_cli('-c',f'''try: compile({source!r},'strings.py','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('unclosed string accepted')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout==message+'\n'
    assert result.stderr==''


def test_deep_strings_and_comment_metadata(run_cli):
    result=run_cli('-c',r'''
import _tokenize, ast, sys
sys.setrecursionlimit(10000)
expr='1'
for _ in range(30): expr='f"{'+expr+'}"'
assert eval(compile(expr,'nested','eval'))=='1'
for _ in range(120): expr='f"{'+expr+'}"'
try: list(_tokenize.TokenizerIter(iter([expr]).__next__,extra_tokens=False))
except SyntaxError as e: assert e.msg=='too many nested f-strings or t-strings'
else: raise AssertionError('depth limit ignored')
expression='(\n'+''.join(' 1 # comment '+str(i)+'\n +' for i in range(12))+' 0\n)'
expected='(\n'+''.join(' 1 \n +' for i in range(12))+' 0\n)'
tpl=eval('t"""{'+expression+'}"""')
assert tpl.interpolations[0].value==12
assert tpl.interpolations[0].expression==expected
debug=eval('f"""{'+expression+'=}"""')
assert debug==expected+'=12'
tpl=eval('t"""{'+expression+'}{'+expression+'}"""')
assert [i.value for i in tpl.interpolations]==[12,12]
for source,value in [(r'f"\N{SNOWMAN}{{x}}"','☃{x}'),(r'f"\u0061\x62"','ab'),(r'f"\""','"'),('f"""a\nb"""','a\nb'),('f""""""',''),('f""',''),('f"{12:}"','12'),('f"{12!s:}"','12'),('f"{12=:}"','12=12'),('f"{(1 != 2)}"','True'),('f"{ {1:2} }"','{1: 2}')]:
    assert eval(source)==value,source
tpl=t'{ 1 + 2 = :04}'
assert tpl.strings==(' 1 + 2 = ','') and tpl.interpolations[0].expression==' 1 + 2 '
assert tpl.interpolations[0].conversion is None
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


@pytest.mark.parametrize('source,message', [
    ('if 1:\n        if 1:\n\t\tpass', 'inconsistent use of tabs and spaces in indentation'),
    ('if 1:\n\tif 1:\n\t\tpass\n        pass', 'inconsistent use of tabs and spaces in indentation'),
    ('if 1:\n    \\q', 'unexpected character after line continuation character'),
    ('if 1:\n    \\\n', 'unexpected EOF while parsing'),
    ('a€b=1', "invalid character '€' (U+20AC)"),
    ('a\u200bb=1', 'invalid non-printable character U+200B'),
    ('\x01', 'invalid non-printable character U+0001'),
])
def test_layout_and_identifier_edges(run_cli,source,message):
    result=run_cli('-c',f'''try: compile({source!r},'layout.py','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('bad layout accepted')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout==message+'\n'
    assert result.stderr==''


def test_continuations_formfeeds_and_numbers(run_cli):
    result=run_cli('-c',r'''
sources=['if 1:\n    \\\n        x=4\n', 'if 1:\n \f    x=4\n', 'x=1+\\\n3\n', 'x=1+\\\r\n3\r\n']
for src in sources:
    ns={}; exec(compile(src,'continued','exec'),ns); assert ns['x']==4
assert (00.5,00e2,01j,1_0.5_0e+1_0,.5e-2,0.e2,0.2J)==(.5,0.,1j,105000000000.,.005,0.,.2j)
assert 999999999999999999999999999999999 == 10**33-1
assert 0xFFFFFFFFFFFFFFFFFFFFFFFF == 2**96-1
assert 1e999 == float('inf') and 1e999j == complex(0,float('inf'))
K=1; assert K==1
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''
