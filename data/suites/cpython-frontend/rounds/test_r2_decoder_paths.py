import pytest


def checked(run_cli,code):
    result=run_cli('-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


@pytest.mark.parametrize('stage', ['constructor','decode','getstate','final'])
@pytest.mark.parametrize('exception', ['MemoryError','UnicodeError'])
def test_incremental_decoder_exception_stages(run_cli,stage,exception):
    checked(run_cli,f'''
import codecs,_tokenize
stage={stage!r}
error={exception}
class Decoder(codecs.IncrementalDecoder):
    def __init__(self,errors='strict'):
        if stage=='constructor': raise error('codec failed')
        super().__init__(errors)
    def decode(self,data,final=False):
        if stage=='decode' or (stage=='final' and final): raise error('codec failed')
        return data.decode('ascii')
    def getstate(self):
        if stage=='getstate': raise error('codec failed')
        return b'',0
def search(name):
    if name=='stagecodec': return codecs.CodecInfo(name=name,encode=codecs.ascii_encode,decode=codecs.ascii_decode,incrementaldecoder=Decoder)
codecs.register(search)
try: list(_tokenize.TokenizerIter(iter([b'x=7']).__next__,encoding='stagecodec',extra_tokens=True))
except error as e: assert str(e)=='codec failed'
else: raise AssertionError('codec exception swallowed')
''')


def test_buffered_decoder_and_final_output(run_cli):
    checked(run_cli,r'''
import codecs,_tokenize,token
class Decoder(codecs.IncrementalDecoder):
    def __init__(self,errors='strict'): super().__init__(errors); self.pending=b''
    def decode(self,data,final=False):
        if final:
            self.pending=b''
            return '9\n'
        self.pending=b'!'
        return 'x='
    def getstate(self): return self.pending,0
def search(name):
    if name=='bufferedcodec': return codecs.CodecInfo(name=name,encode=codecs.ascii_encode,decode=codecs.ascii_decode,incrementaldecoder=Decoder)
codecs.register(search)
for ending in [[],[b'']]:
    tokens=list(_tokenize.TokenizerIter(iter([b'source']+ending).__next__,encoding='bufferedcodec',extra_tokens=True))
    assert [(t[0],t[1]) for t in tokens]==[(token.NAME,'x'),(token.OP,'='),(token.NUMBER,'9'),(token.NEWLINE,'\n'),(token.ENDMARKER,'')]
    assert tokens[2][2:4]==((1,2),(1,3))
''')


def test_multiple_lines_in_a_readline_chunk(run_cli):
    checked(run_cli,r'''
import _tokenize,token
source='a=1\nb=2\n# tail\nc=3'
for encoding in [None,'utf-8','latin-1']:
    kw={'extra_tokens':True}
    if encoding: kw['encoding']=encoding
    chunks=[source if encoding is None else source.encode(encoding)]
    tokens=list(_tokenize.TokenizerIter(iter(chunks).__next__,**kw))
    assert [(t[1],t[2],t[3]) for t in tokens if t[0]==token.NAME]==[
        ('a',(1,0),(1,1)),('b',(2,0),(2,1)),('c',(4,0),(4,1))]
    assert [t[1] for t in tokens if t[0]==token.COMMENT]==['# tail']
    assert tokens[-1][0]==token.ENDMARKER
''')


def test_tokenizer_reader_cycle_collection(run_cli):
    checked(run_cli,r'''
import gc,weakref,_tokenize
class Reader:
    def __init__(self):
        self.lines=iter(['x=1\n'])
        self.tokens=_tokenize.TokenizerIter(self.readline,extra_tokens=True)
    def readline(self): return next(self.lines)
reader=Reader()
assert next(reader.tokens)[1]=='x'
reference=weakref.ref(reader)
del reader
gc.collect()
assert reference() is None
''')


@pytest.mark.parametrize('data', [
    b'\xef\xbb\xbf',b'\xef\xbb\xbf# coding: UTF_8',
    b'# coding:\n# coding: latin-1\nprint("ok")',
    b'# coding! coding: UTF_8\nprint("ok")',
    b'\n# coding: ISO_8859_1\nprint("ok")',
    b'# coding: latin-1-suffix\nprint("ok")',
    b'# coding: iso-8859-1-suffix\nprint("ok")',
    b'\t\f# coding: utf-8\nprint("ok")',
])
def test_encoding_cookie_scan_boundaries(run_cli,tmp_path,data):
    path=tmp_path/'cookie.py'
    path.write_bytes(data)
    result=run_cli(str(path))
    expected='' if data.startswith(b'\xef\xbb\xbf') else 'ok\n'
    assert (result.exit_code,result.stdout,result.stderr)==(0,expected,''),result.stderr


def test_multibyte_source_errors_show_decoded_lines(run_cli,tmp_path):
    path=tmp_path/'encoded.py'
    text='# coding: shift_jis\n名前 = 1\n名前 +\n'
    path.write_bytes(text.encode('shift_jis'))
    result=run_cli(str(path))
    assert result.exit_code==1 and result.stdout==''
    assert result.stderr.splitlines()[-1]=='SyntaxError: invalid syntax'
    assert result.stderr.splitlines()[0]==f'  File "{path}", line 3'
    assert result.stderr.splitlines()[1]=='    名前 +'
