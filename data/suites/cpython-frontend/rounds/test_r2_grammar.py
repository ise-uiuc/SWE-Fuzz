import pytest


def checked(run_cli, code, *args):
    result = run_cli(*args, '-c', code + '\nprint("verified")\n')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('operator', [
    '+=', '-=', '*=', '/=', '//=', '%=', '**=', '<<=', '>>=', '&=', '|=', '^=', '@=',
    '==', '!=', '<=', '>=', '<', '>', 'in', 'not in', 'is', 'is not',
    '+', '-', '*', '/', '//', '%', '@', '**', '<<', '>>', '&', '|', '^', 'and', 'or',
])
def test_missing_operator_operand(run_cli, operator):
    checked(run_cli, f'''
for source in [{('a '+operator)!r}, {('a '+operator+' ;')!r}]:
    try: compile(source, 'operand.py', 'exec')
    except SyntaxError as e: assert e.msg == 'invalid syntax', (source,e.msg)
    else: raise AssertionError('missing operand compiled')
''')


def test_all_augmented_operators_execute(run_cli):
    checked(run_cli, r'''
cases = [('+=',7),('-=',3),('*=',10),('/=',2.5),('//=',2),('%=',1),
         ('**=',25),('<<=',20),('>>=',1),('&=',0),('|=',7),('^=',7)]
for op, expected in cases:
    for target,setup,read in [('x','x=5','x'),('obj.x','class C: pass\nobj=C(); obj.x=5','obj.x'),('a[0]','a=[5]','a[0]')]:
        ns={}; exec(compile(setup+'\n'+target+' '+op+' 2','aug.py','exec'),ns)
        assert eval(read,ns)==expected, (op,target)
''')


@pytest.mark.parametrize('pattern,value,bindings', [
    ('1+2j', '1+2j', {}), ('1-2j', '1-2j', {}), ('-1+2j', '-1+2j', {}),
    ('-1-2j', '-1-2j', {}), ('1j', '1j', {}), ('-1j', '-1j', {}),
    ('None', 'None', {}), ('True', 'True', {}), ('0', '0', {}),
    ('{1:a,}', '{1:7}', {'a':7}), ('{1:a, **rest,}', '{1:7,2:8}', {'a':7,'rest':{2:8}}),
    ('{**rest,}', '{2:8}', {'rest':{2:8}}),
    ('(a,)', '(7,)', {'a':7}), ('(a,b,)', '(7,8)', {'a':7,'b':8}),
    ('[a,]', '[7]', {'a':7}), ('[]', '[]', {}), ('()', '()', {}),
    ('[a,*rest,b]', '[7,8,9,10]', {'a':7,'rest':[8,9],'b':10}),
    ('C(a,)', 'C(7,8)', {'a':7}), ('C(a,b,)', 'C(7,8)', {'a':7,'b':8}),
    ('C(x=a,)', 'C(7,8)', {'a':7}), ('C(a,y=b,)', 'C(7,8)', {'a':7,'b':8}),
])
def test_pattern_parser_alternatives(run_cli, pattern, value, bindings):
    source = f'''matched=False
match {value}:
 case {pattern}: matched=True
assert matched
'''
    checked(run_cli, f'''
class C:
    __match_args__=('x','y')
    def __init__(self,x,y): self.x=x; self.y=y
ns={{'C':C}}
exec(compile({source!r},'pattern.py','exec'),ns)
assert {{name:ns[name] for name in {list(bindings)!r}}} == {bindings!r}
''')


def test_complex_pattern_diagnostics(run_cli):
    checked(run_cli, r'''
for pattern,message in [('1+2','imaginary number required in complex literal'),
                        ('1-2','imaginary number required in complex literal'),
                        ('1j+2j','real number required in complex literal'),
                        ('1j-2j','real number required in complex literal')]:
    for p in [pattern, '{'+pattern+': v}']:
        try: compile('match x:\n case '+p+': pass','complex.py','exec')
        except SyntaxError as e: assert e.msg==message, (p,e.msg)
        else: raise AssertionError('invalid complex pattern compiled')
''')


def test_function_type_incomplete_alternatives(run_cli):
    checked(run_cli, r'''
import ast
for params in ['int,','int,*str,','int,**str,','*str,','**str,','*str,**int,',
               '*','**','int,*','int,**','int,*str,**','*str,**']:
    try: ast.parse('('+params+') -> int',mode='func_type')
    except SyntaxError as e: assert e.msg=='invalid syntax', (params,e.msg)
    else: raise AssertionError('invalid function type compiled')
''')


def test_older_grammar_boundaries(run_cli):
    checked(run_cli, r'''
import ast
cases=[('class C[T]: pass',11,'Type parameter lists are only supported in Python 3.12 and greater'),
       ('async def f[T](): pass',11,'Type parameter lists are only supported in Python 3.12 and greater')]
for source,version,message in cases:
    try: ast.parse(source,feature_version=(3,version))
    except SyntaxError as e: assert e.msg==message, (source,e.msg)
    else: raise AssertionError('old grammar accepted new syntax')
''')


@pytest.mark.parametrize('prefix', ['f','t'])
def test_replacement_field_endings(run_cli, prefix):
    checked(run_cli, f'''
prefix={prefix!r}
for content,message in [
    ('{{x=;}}', "expecting '!', or ':', or '}}'"),
    ('{{x!r;}}', "expecting ':' or '}}'"),
    ('{{x!r=}}', "expecting ':' or '}}'"),
    ('{{x!r:spec', "expecting '}}', or format specs"),
    ('{{x:spec', "expecting '}}', or format specs"),
    ('{{x!r', "expecting '}}'"),
    ('{{x=', "expecting '}}'"),
    ('{{x=!:}}', 'missing conversion character'),
]:
    try: compile(prefix+repr(content),'field.py','exec')
    except SyntaxError as e: assert e.msg==prefix+'-string: '+message, (content,e.msg)
    else: raise AssertionError('invalid field compiled')
''')
