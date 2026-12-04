import pytest


def checked(run_cli, code, *args):
    result=run_cli(*args,'-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_number_keyword_adjacency_warning_recovery(run_cli):
    checked(run_cli,r'''
import ast,warnings
for literal,kind in [('1','decimal'),('0x1','hexadecimal'),('0o1','octal'),
                     ('0b1','binary'),('1.0','decimal'),('1j','imaginary'),('00','decimal')]:
    sources=[literal+'and 2',literal+'or 2',literal+'in [1]',literal+'not in [1]',
             literal+'is marker',literal+'if True else 2',
             '['+literal+'for x in []]', '0 if '+literal+'else 2']
    if kind=='hexadecimal': sources=sources[1:6]
    for source in sources:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always',SyntaxWarning)
            tree=ast.parse(source,mode='eval')
        assert isinstance(tree,ast.Expression)
        assert [(type(w.message),str(w.message)) for w in caught]==[(SyntaxWarning,'invalid '+kind+' literal')],(source,caught)
''')


def test_extra_tokens_allow_incomplete_exponents(run_cli):
    checked(run_cli,r'''
import _tokenize,token
for source,number,name in [('1e','1','e'),('1E','1','E'),('1e_name','1','e_name'),
                           ('0E','0','E'),('0.e','0.','e'),('1.2Efoo','1.2','Efoo')]:
    tokens=list(_tokenize.TokenizerIter(iter([source]).__next__,extra_tokens=True))
    assert [(t[0],t[1]) for t in tokens]==[(token.NUMBER,number),(token.NAME,name),
                                          (token.NEWLINE,''),(token.ENDMARKER,'')],tokens
''')


@pytest.mark.parametrize('prefix',['f','t','rf','rt'])
def test_escaped_braces_and_expression_punctuation(run_cli,prefix):
    checked(run_cli, f'''
import warnings
prefix={prefix!r}
for content,strings,values in [
    (r'\\{{1}}',('\\\\',''),[1]),
    (r'\\}}}}',('\\\\}}',),[]),
    ('{{1 != 2}}',('',''),[True]),
    ('{{dict(x=1)}}',('',''),[{{'x':1}}]),
]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always',SyntaxWarning)
        result=eval(prefix+'"'+content+'"')
    if 't' in prefix:
        assert result.strings==strings,(content,result.strings)
        assert [i.value for i in result.interpolations]==values
    else:
        expected=strings[0]+(str(values[0])+strings[1] if values else '')
        assert result==expected,(content,result)
    expected_warning = [] if prefix.startswith('r') or not content.startswith('\\\\') else [
        '"\\\\'+('}}' if values==[] else '{{')+'" is an invalid escape sequence. Such sequences will not work in the future. Did you mean "\\\\\\\\'+('}}' if values==[] else '{{')+'"? A raw string is also an option.']
    assert [str(w.message) for w in caught]==expected_warning,(content,[str(w.message) for w in caught])
''')


@pytest.mark.parametrize('prefix',['f','t'])
def test_brace_escape_warning_as_error(run_cli,prefix):
    checked(run_cli,f'''
for brace,source in [('{{',{(prefix+'"\\{1}"')!r}),('}}',{(prefix+'"\\}}"')!r})]:
    try: compile(source,'brace.py','eval')
    except SyntaxError as e:
        assert e.msg=='"\\\\'+brace+'" is an invalid escape sequence. Did you mean "\\\\\\\\'+brace+'"? A raw string is also an option.',e.msg
    else: raise AssertionError(source)
''','-W','error::SyntaxWarning')


def test_comment_after_conversion_and_nested_keyword_assignment(run_cli):
    checked(run_cli,r'''
source='t"""{dict(x=1) # before\n!r # after\n}"""'
template=eval(source)
assert template.strings==('','')
assert template.interpolations[0].value=={'x':1}
assert template.interpolations[0].expression=='dict(x=1) \n'
assert template.interpolations[0].conversion=='r'
assert eval('f"""{dict(x=1) # before\n!r # after\n}"""')=="{'x': 1}"
''')


def test_incremental_decoder_compacts_unconsumed_tail(run_cli):
    checked(run_cli,r'''
import codecs,_tokenize,token
class Decoder(codecs.IncrementalDecoder):
    def decode(self,data,final=False):
        self.pending = b'!' if data.endswith(b'=') else b''
        return data.decode('ascii')
    def getstate(self): return self.pending,0
def search(name):
    if name=='tailcodec': return codecs.CodecInfo(name=name,encode=codecs.ascii_encode,
        decode=codecs.ascii_decode,incrementaldecoder=Decoder)
codecs.register(search)
tokens=list(_tokenize.TokenizerIter(iter([b'a=1\nb=',b'2\nc=',b'3\n']).__next__,encoding='tailcodec',extra_tokens=True))
assert [(t[0],t[1]) for t in tokens]==[
    (token.NAME,'a'),(token.OP,'='),(token.NUMBER,'1'),(token.NEWLINE,'\n'),
    (token.NAME,'b'),(token.OP,'='),(token.NUMBER,'2'),(token.NEWLINE,'\n'),
    (token.NAME,'c'),(token.OP,'='),(token.NUMBER,'3'),(token.NEWLINE,'\n'),(token.ENDMARKER,'')]
assert [(t[2],t[3]) for t in tokens if t[0]==token.NUMBER]==[((1,2),(1,3)),((2,2),(2,3)),((3,2),(3,3))]
''')


def test_string_reader_errors_inside_literal(run_cli):
    checked(run_cli,r'''
import _tokenize
for source in ['x='+prefix+chr(34)*3+'abc' for prefix in ['','f','t']]:
    lines=iter([source])
    def read():
        try: return next(lines)
        except StopIteration: raise MemoryError('literal reader failed')
    try: list(_tokenize.TokenizerIter(read,extra_tokens=False))
    except MemoryError as e: assert str(e)=='literal reader failed'
    else: raise AssertionError('reader failure swallowed')
''')
