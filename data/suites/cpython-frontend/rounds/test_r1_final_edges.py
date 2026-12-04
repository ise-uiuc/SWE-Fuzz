import pytest


@pytest.mark.parametrize('params,message',[
    ('(a)','Function parameters cannot be parenthesized'),
    ('*args,a,/','/ must be ahead of *'),
    ('a,/*args','expected comma between / and *'),
    ('a=','expected default value expression'),
    ('*args,*more','* may appear only once'),
    ('**kwargs,*args','parameters cannot follow var-keyword parameter'),
    ('**kwargs,**more','parameters cannot follow var-keyword parameter'),
    ('**kwargs,/','parameters cannot follow var-keyword parameter'),
])
def test_more_invalid_function_parameters(run_cli,params,message):
    result=run_cli('-c',f'''try: compile({'def f('+params+'): pass'!r},'params','exec')
except SyntaxError as e: print(e.msg)
else: raise AssertionError('invalid parameters compiled')
''')
    assert (result.exit_code,result.stdout,result.stderr)==(0,message+'\n','')


def test_huge_decimal_and_old_numeric_grammar(run_cli):
    result=run_cli('-X','int_max_str_digits=640','-c',r'''
import ast
try: compile('1'*650,'large','exec')
except SyntaxError as e:
    assert e.msg=='Exceeds the limit (640 digits) for integer string conversion: value has 650 digits; use sys.set_int_max_str_digits() to increase the limit - Consider hexadecimal for huge integer literals to avoid decimal conversion limits.'
    assert (e.offset,e.end_offset)==(0,0)
else: raise AssertionError('decimal limit ignored')
assert eval('0x'+'f'*650)==2**2600-1
try: ast.parse('1_0',feature_version=(3,5))
except SyntaxError as e: assert e.msg=='Underscores in numeric literals are only supported in Python 3.6 and greater'
else: raise AssertionError('old grammar accepted underscores')
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


def test_constant_identity_and_private_names(run_cli):
    result=run_cli('-c',r'''
import math, struct
source='def f():\n return ("private_name",("other_name",)),frozenset({"private_name","other_name"}),[1,2,3][1:2]\ndef g():\n return ("private_name",("other_name",)),frozenset({"private_name","other_name"}),[1,2,3][1:2]\n'
ns={};exec(compile(source,'interning','exec'),ns)
a,b=ns['f'](),ns['g']()
assert a==b==(('private_name',('other_name',)),frozenset({'private_name','other_name'}),[2])
assert a[0] is b[0]
ns={};exec('class ___:\n __x=1\n def __f(self): return self.__x\n',ns)
assert ns['___']().__f()==1
class _Private:
    __x=3
    __magic__=5
    def value(self): return self.__x,self.__magic__
assert _Private().value()==(3,5)
assert _Private._Private__x==3
class Parent:
    value=4
    def f(self): return 5
class Child(Parent):
    def f(self): return super(Child,self).f()+super().value
assert Child().f()==9
for text,expected in [('(-0.0,0.0)',(b'\x80',b'\x00')),('(-0j,0j)',None)]:
    values=eval(compile(text,'zeros','eval'))
    if expected is not None: assert tuple(struct.pack('>d',v)[:1] for v in values)==expected
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


def test_deep_block_limit_and_exception_unwinding(run_cli):
    result=run_cli('-W','ignore::SyntaxWarning','-c',r'''
def returning_from_for():
    for x in range(3): return x+8
assert returning_from_for()==8
def cleanup():
    for x in range(2):
        try: raise ValueError('v')
        except ValueError as e:
            if x==0: continue
            break
    return x
assert cleanup()==1
def nested_finally():
    try:
        try: return 1
        finally: return 2
    finally: return 3
assert nested_finally()==3
def finally_break():
    for x in range(2):
        try: raise ValueError
        finally: break
    return 4
assert finally_break()==4
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


def test_readline_eof_and_decoder_exceptions(run_cli):
    result=run_cli('-c',r'''
import _tokenize,codecs,token
for encoding,end in [(None,''),('utf-8',b''),('latin-1',b'')]:
    kw={'extra_tokens':True}
    if encoding is not None:kw['encoding']=encoding
    tokens=list(_tokenize.TokenizerIter(lambda:end,**kw))
    assert tokens==[(token.ENDMARKER,'',(1,0),(1,0),'')]
class Decoder(codecs.IncrementalDecoder):
    def decode(self,data,final=False): return data.decode('ascii')
    def getstate(self): raise ValueError('state failed')
def search(name):
    if name=='badgetstate':return codecs.CodecInfo(name=name,encode=codecs.ascii_encode,decode=codecs.ascii_decode,incrementaldecoder=Decoder)
codecs.register(search)
try:list(_tokenize.TokenizerIter(iter([b'x=1']).__next__,extra_tokens=True,encoding='badgetstate'))
except ValueError as e:assert str(e)=='state failed'
else:raise AssertionError('decoder state exception swallowed')
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''


def test_single_input_trailing_comments(run_cli):
    result=run_cli('-c',r'''
for suffix in ['\n# comment','\n \t\f# comment\n','\n\n','\n# last\n \t']:
    ns={};exec(compile('x=1'+suffix,'single','single'),ns);assert ns['x']==1
for mode,source in [('exec',''),('eval','1'),('single','x=1')]:
    code=compile(source,'mode',mode)
    if mode=='eval':assert eval(code)==1
    else:exec(code,{})
print('verified')
''')
    assert result.exit_code==0,result.stderr
    assert result.stdout=='verified\n'
    assert result.stderr==''
