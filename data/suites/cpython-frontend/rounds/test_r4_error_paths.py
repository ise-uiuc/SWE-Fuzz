"""Compile failures must survive surrounding targets, patterns and cleanup."""

import pytest


def checked(run_cli, source, *options):
    result = run_cli(*options, '-c', source + '\nprint("verified")\n')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


def test_codegen_reserved_attribute_targets(run_cli):
    checked(run_cli, r'''
targets=['obj.__debug__', '(obj.__debug__,x)', '[x,obj.__debug__]',
         '(x,*obj.__debug__)', '[*obj.__debug__]']
sources=[]
for target in targets:
    sources.extend([target+'=values', 'a='+target+'=values',
                    'for '+target+' in values: pass',
                    'with cm() as '+target+': pass',
                    'with cm(), cm() as '+target+': pass',
                    'async for '+target+' in values: pass',
                    'async with cm() as '+target+': pass',
                    'async with cm(), cm() as '+target+': pass'])
    for form in ['[x for {} in values]', '{{x for {} in values}}',
                 '{{x:x for {} in values}}', '(x for {} in values)',
                 '[x async for {} in values]', '(x async for {} in values)']:
        sources.append(form.format(target))
for op in ['+=','-=','*=','/=','//=','%=','**=','<<=','>>=','&=','|=','^=','@=']:
    sources.append('obj.__debug__ '+op+' 1')
sources.extend(['obj.__debug__: int=1', '(obj.__debug__): int=1'])
for body in sources:
    source='async def f():\n '+body.replace('\n','\n ')
    try: compile(source,'targets.py','exec')
    except SyntaxError as e: assert e.msg=='cannot assign to __debug__',(source,e.msg)
    else: raise AssertionError(source)
for target in ['obj.__debug__','(obj.__debug__,x)','[x,obj.__debug__]']:
    try: compile('del '+target,'delete.py','exec')
    except SyntaxError as e: assert e.msg=='cannot delete __debug__',e.msg
    else: raise AssertionError(target)
''')


@pytest.mark.parametrize('clause', ['except ValueError as error', 'except* ValueError as error'])
def test_named_handler_codegen_errors(run_cli, clause):
    checked(run_cli, rf'''
sources=[
    'try: pass\n{clause}:\n (1)()',
    'try: pass\n{clause}: pass\nelse:\n (1)()',
    'try: pass\n{clause}: pass\nfinally:\n (1)()',
    'try:\n (1)()\n{clause}: pass',
]
for source in sources:
    try: compile(source,'handler.py','exec')
    except SyntaxError as e: assert e.msg=="'int' object is not callable; perhaps you missed a comma?",e.msg
    else: raise AssertionError(source)
''', '-W', 'error::SyntaxWarning')


@pytest.mark.parametrize('statement', ['return value', 'return', 'break', 'continue'])
def test_finally_error_during_control_flow_unwind(run_cli, statement):
    source = 'def f():\n for value in values:\n  try:\n   ' + statement + '\n  finally:\n   (1)()'
    checked(run_cli, f'''
try: compile({source!r},'unwind.py','exec')
except SyntaxError as e:
    assert e.msg=="'int' object is not callable; perhaps you missed a comma?",e.msg
    assert e.lineno==6
else: raise AssertionError('cleanup error lost')
''', '-W', 'error::SyntaxWarning')


def test_nested_pattern_codegen_rejections(run_cli):
    checked(run_cli, r'''
bad='[a,a]'
patterns=[bad, '('+bad+')', bad+' as whole', '['+bad+']',
          '['+bad+', *rest]', '[*rest, '+bad+']', '[head, '+bad+', tail]',
          '{"key":'+bad+'}', '{"key":'+bad+', **rest}',
          'C('+bad+')', 'C(x='+bad+')', 'C(head,x='+bad+')',
          bad+' | [a]', '[a] | '+bad, '['+bad+' | [a]]']
for pattern in patterns:
    source='match subject:\n case '+pattern+': pass'
    try: compile(source,'patterns.py','exec')
    except SyntaxError as e: assert e.msg=="multiple assignments to name 'a' in pattern",(pattern,e.msg)
    else: raise AssertionError(pattern)
for pattern in ['[x,*x]', '[*x,x]', '[x] as x', 'C(x,x)',
                'C(x,x=x)', '{"key":x,**x}', '[[x],x]']:
    try: compile('match subject:\n case '+pattern+': pass','stores.py','exec')
    except SyntaxError as e: assert e.msg=="multiple assignments to name 'x' in pattern",(pattern,e.msg)
    else: raise AssertionError(pattern)
''')


def test_symbol_table_errors_in_targets_and_annotations(run_cli):
    checked(run_cli, r'''
bad='(__debug__:=1)'
sources=[]
for target in [bad+'.field', bad+'[0]', 'obj['+bad+']',
               'obj['+bad+':]', 'obj[:'+bad+']', 'obj[::'+bad+']']:
    sources.extend([target+'=1', target+'+=1', 'del '+target,
                    target+': int', target+': int=1',
                    'for '+target+' in values: pass',
                    'with cm() as '+target+': pass',
                    'async for '+target+' in values: pass',
                    'async with cm() as '+target+': pass'])
for header in ['def f', 'async def f']:
    for params in ['x: (yield 1), /', '*args: (yield 1)', '**kw: (yield 1)',
                   '*, x: (yield 1)', 'x:int,/,y:(yield 1)']:
        source=header+'('+params+'): pass'
        try: compile(source,'annotations.py','exec')
        except SyntaxError as e: assert e.msg=='yield expression cannot be used within an annotation',(source,e.msg)
        else: raise AssertionError(source)
for body in sources:
    source='async def f():\n '+body.replace('\n','\n ')
    try: compile(source,'binding.py','exec')
    except SyntaxError as e: assert e.msg=='cannot assign to __debug__',(source,e.msg)
    else: raise AssertionError(source)
''')


def test_complex_pattern_parser_action_propagation(run_cli):
    checked(run_cli, r'''
for bad,message in [('1+2','imaginary number required in complex literal'),
                    ('1j+2j','real number required in complex literal')]:
    patterns=[bad, bad+' as whole', '['+bad+']', '('+bad+',)',
              bad+' | 3', '3 | '+bad, 'C('+bad+')', 'C(x='+bad+')',
              '{'+bad+': value}', '{0: value, '+bad+': other}',
              '{0:'+bad+'}', 'C(0,x='+bad+')']
    for pattern in patterns:
        source='match subject:\n case '+pattern+': pass'
        try: compile(source,'complex.py','exec')
        except SyntaxError as e: assert e.msg==message,(pattern,e.msg)
        else: raise AssertionError(pattern)
''')


def test_function_type_parser_preserves_string_errors(run_cli):
    checked(run_cli, r'''
import ast
bad=r"'\q'"
params=[bad, bad+',int', 'int,'+bad, '*'+bad, '**'+bad,
        'int,*'+bad, 'int,**'+bad, '*int,**'+bad,
        'int,*str,**'+bad, bad+',*str,**float']
message=r'"\q" is an invalid escape sequence. Did you mean "\\q"? A raw string is also an option.'
for source in ['('+p+') -> int' for p in params]+['(int) -> '+bad]:
    try: ast.parse(source,mode='func_type')
    except SyntaxError as e: assert e.msg==message,(source,e.msg)
    else: raise AssertionError(source)
''', '-W', 'error::SyntaxWarning')
