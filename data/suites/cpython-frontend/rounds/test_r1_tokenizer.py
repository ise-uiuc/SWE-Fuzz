import pytest


def test_tokenize_positions_and_roundtrip(run_cli):
    result = run_cli('-c', r'''
import io, tokenize, token
src = 'if True:\r\n\tα = (1 +\r\n\t     2) # comment\r\n\r\n'
t = list(tokenize.generate_tokens(io.StringIO(src).readline))
assert [(x.string,x.start,x.end) for x in t if x.type == token.NAME] == [('if',(1,0),(1,2)),('True',(1,3),(1,7)),('α',(2,1),(2,2))]
assert [(x.string,x.start,x.end) for x in t if x.type == token.INDENT] == [('\t',(2,0),(2,1))]
assert [x.string for x in t if x.type == token.COMMENT] == ['# comment']
assert [x.string for x in t if x.type == token.NL] == ['\r\n','\r\n']
assert [x.string for x in t if x.type == token.NEWLINE] == ['\r\n','\r\n']
assert tokenize.untokenize(t) == src
for text in ['', '# comment', '\n\n', 'x=1', 'x=1\n', 'x=1\r\n', 'if 1:\n  pass', 'x=(\n 1\n)\n', 'x="""a\nb"""\n', 'x=f"{{{1}}}"\n', 'x=t"a{1}b"\n']:
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    assert tokens[-1].type == token.ENDMARKER
    roundtrip = tokenize.untokenize(tokens)
    assert roundtrip.rstrip('\r\n') == text.rstrip('\r\n'), (text,roundtrip)
for data in [b'x=1\n', b'# coding: latin-1\nx="\xe9"\n', b'\xef\xbb\xbfx=1\n']:
    tokens=list(tokenize.tokenize(io.BytesIO(data).readline))
    assert tokens[0].type == token.ENCODING
    assert tokens[-1].type == token.ENDMARKER
    assert [(x.type,x.string) for x in tokenize.tokenize(io.BytesIO(tokenize.untokenize(tokens)).readline)] == [(x.type,x.string) for x in tokens]
print('verified')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


@pytest.mark.parametrize('encoding,chunks', [
    (None, ['x=1\n']),
    (None, ['x=1\ny=2\n']),
    (None, ['x=1']),
    (None, ['x=1\n\n']),
    ('utf-8', [b'x=1\n']),
    ('utf-8', [b'x="\xff"\n']),
    ('utf-8', [b'x="\xc3', b'\xa9"\n']),
    ('latin-1', [b'x="\xe9"\n']),
    ('utf-16', ['x=1\n'.encode('utf-16')]),
    ('utf-16-le', [b'\xff\xfe'+ 'x=1\n'.encode('utf-16-le')]),
    ('utf-16-be', [b'\xfe\xff'+ 'x=1\n'.encode('utf-16-be')]),
])
@pytest.mark.parametrize('extra', [True, False])
def test_readline_chunks(run_cli, encoding, chunks, extra):
    source = f'''
import _tokenize, token
chunks = iter({chunks!r})
kwargs = {{'extra_tokens': {extra!r}}}
encoding = {encoding!r}
if encoding is not None: kwargs['encoding'] = encoding
tokens = list(_tokenize.TokenizerIter(chunks.__next__, **kwargs))
names = [item[1] for item in tokens if item[0] == token.NAME]
assert names == {(['x', 'y'] if chunks == ['x=1\ny=2\n'] else ['x'])!r}, names
assert tokens[-1][0] == token.ENDMARKER
print('verified')
'''
    result = run_cli('-c', source)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


@pytest.mark.parametrize('expression,encoding,error,message', [
    ('lambda: 1', None, 'TypeError', 'readline() returned a non-string object'),
    ('lambda: "x=1\\n"', 'utf-8', 'TypeError', 'readline() returned a non-bytes object'),
    ('lambda: b"x=1\\n"', None, 'TypeError', 'readline() returned a non-string object'),
    ('iter([b"x=1\\n"]).__next__', 'unknown_codec', 'LookupError', 'unknown encoding: unknown_codec'),
    ('bad', None, 'ValueError', 'reader failed'),
    ('lambda: "\\ud800"', None, 'UnicodeEncodeError', "'utf-8' codec can't encode character '\\ud800' in position 0: surrogates not allowed"),
])
def test_readline_failures(run_cli, expression, encoding, error, message):
    source = f'''
import _tokenize
def bad(): raise ValueError('reader failed')
kwargs = {{'extra_tokens': True}}
encoding = {encoding!r}
if encoding is not None: kwargs['encoding'] = encoding
try: list(_tokenize.TokenizerIter({expression}, **kwargs))
except {error} as e: print(str(e))
else: raise AssertionError('expected reader error')
'''
    result = run_cli('-c', source)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == message + '\n'
    assert result.stderr == ''


@pytest.mark.parametrize('state,expected', [
    ('None', 'incremental decoder getstate() must return (bytes, int)'),
    ('(b"",)', 'incremental decoder getstate() must return (bytes, int)'),
    ('("", 0)', 'incremental decoder getstate() must return (bytes, int)'),
    ('(b"", "bad")', 'incremental decoder getstate() must return (bytes, int)'),
])
def test_custom_decoder_state_validation(run_cli, state, expected):
    source = f'''
import codecs, _tokenize
class Decoder(codecs.IncrementalDecoder):
    def decode(self, data, final=False): return data.decode('ascii')
    def getstate(self): return {state}
def search(name):
    if name == 'badstate': return codecs.CodecInfo(name='badstate', encode=codecs.ascii_encode, decode=codecs.ascii_decode, incrementaldecoder=Decoder)
codecs.register(search)
try: list(_tokenize.TokenizerIter(iter([b'x=1']).__next__, encoding='badstate', extra_tokens=True))
except TypeError as e: print(str(e))
else: raise AssertionError('bad state accepted')
'''
    result = run_cli('-c', source)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == expected + '\n'
    assert result.stderr == ''


@pytest.mark.parametrize('body,error,message', [
    ('return 1', 'TypeError', "decoder should return a string result, not 'int'"),
    ('raise ValueError("decode failed")', 'ValueError', 'decode failed'),
    ('return "\\ud800"', 'UnicodeEncodeError', "'utf-8' codec can't encode character '\\ud800' in position 0: surrogates not allowed"),
])
def test_custom_decoder_failures(run_cli, body, error, message):
    source = f'''
import codecs, _tokenize
class Decoder(codecs.IncrementalDecoder):
    def decode(self,data,final=False): {body}
def search(name):
    if name == 'broken': return codecs.CodecInfo(name='broken',encode=codecs.ascii_encode,decode=codecs.ascii_decode,incrementaldecoder=Decoder)
codecs.register(search)
try: list(_tokenize.TokenizerIter(iter([b'x=1\\n']).__next__,encoding='broken',extra_tokens=True))
except {error} as e: print(str(e))
else: raise AssertionError('bad decoder accepted')
'''
    result = run_cli('-c', source)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == message + '\n'
    assert result.stderr == ''


def test_compile_encoded_buffers(run_cli):
    result = run_cli('-c', r'''
for data in [b'# coding: latin-1\ns="\xe9"', bytearray(b'# coding: latin-1\ns="\xe9"'), memoryview(b'# coding: latin-1\ns="\xe9"')]:
    ns={}; exec(compile(data,'bytes','exec'),ns); assert ns['s']=='é'
for text in ['x=1\r\ny=2\r', 'x=1\ry=2', 'x=1\n#last']:
    ns={}; exec(compile(text,'lines','exec'),ns); assert ns['x']==1
try: compile('x=1\x00','null','exec')
except SyntaxError as e: assert e.msg=='source code string cannot contain null bytes'
else: raise AssertionError
print('verified')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''
