"""Parser action failures must preserve the original string diagnostic."""

import pytest


def check_sources(run_cli, sources, expected=None):
    message = r'"\q" is an invalid escape sequence. Did you mean "\\q"? A raw string is also an option.'
    result = run_cli('-W', 'error::SyntaxWarning', '-c', f'''
errors=[]
expected={expected or {}!r}
for source in {sources!r}:
    try: compile(source, 'string_action.py', 'exec')
    except SyntaxError as e:
        if e.msg != expected.get(source,{message!r}): errors.append((source,e.msg))
        assert e.filename == 'string_action.py'
    else: raise AssertionError(source)
assert errors==[],errors
print('verified')
''')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('literal', [r"'\q'", r"b'\q'", r"f'\q{x}'", r"t'\q{x}'"])
def test_expression_action_failures(run_cli, literal):
    bad = literal
    expressions = [bad, '+'+bad, '-'+bad, '~'+bad, 'not '+bad,
                   '('+bad+',)', '['+bad+']', '{'+bad+'}', '{'+bad+':x}', '{x:'+bad+'}',
                   '{**'+bad+'}', '[*'+bad+']', 'f('+bad+')', 'f(x='+bad+')',
                   'f(*'+bad+')', 'f(**'+bad+')', bad+'()', bad+'.attr', bad+'[x]',
                   'obj['+bad+']', 'obj['+bad+':]', 'obj[:'+bad+']', 'obj[::'+bad+']',
                   'obj[x,'+bad+']', 'obj[*'+bad+']',
                   bad+' if x else y', 'x if '+bad+' else y', 'x if y else '+bad,
                   'lambda: '+bad, 'lambda x='+bad+':x', 'lambda *,x='+bad+':x',
                   '(x:='+bad+')', 'f"{'+bad+'}"', 't"{'+bad+'}"',
                   'f"{x:{'+bad+'}}"', 't"{x:{'+bad+'}}"']
    for operator in ['+', '-', '*', '/', '//', '%', '@', '**', '<<', '>>', '|', '&', '^',
                     '==', '!=', '<=', '>=', '<', '>', 'in', 'not in', 'is', 'is not', 'and', 'or']:
        expressions.extend([bad+' '+operator+' x', 'x '+operator+' '+bad])
    for template in ['[{} for x in y]', '{{{} for x in y}}', '{{x:{} for x in y}}',
                     '({} for x in y)', '[x for x in {}]', '[x for x in y if {}]',
                     '[x for x in y for z in {}]', '[x async for x in {}]']:
        expressions.append(template.format(bad))
    sources = ['async def run():\n return '+expr for expr in expressions]
    sources += ['def run():\n '+expr for expr in ['yield '+bad, 'yield from '+bad]]
    sources += ['async def run():\n await '+bad]
    check_sources(run_cli, sources)


def test_statement_action_failures(run_cli):
    bad = r"'\q'"
    sources = [
        'x='+bad, 'a=b='+bad, 'x: int='+bad, 'x: '+bad, '(x): '+bad,
        'obj.field: '+bad, 'obj[0]: '+bad, 'obj['+bad+']=1',
        'obj['+bad+']+=1', 'del obj['+bad+']',
        'return '+bad, 'raise '+bad, 'raise ValueError from '+bad,
        'assert '+bad, 'assert x,'+bad, 'assert ('+bad+',x)',
        'if '+bad+': pass', 'if x: pass\nelif '+bad+': pass',
        'while '+bad+': pass', 'for x in '+bad+': pass',
        'with '+bad+' as x: pass', 'with x, '+bad+' as y: pass',
        'with (x, '+bad+'): pass', 'async with '+bad+': pass',
        'async for x in '+bad+': pass',
        'try: pass\nexcept '+bad+': pass', 'try: pass\nexcept* '+bad+': pass',
        'match '+bad+':\n case _: pass', 'match x:\n case _ if '+bad+': pass',
        'match x:\n case '+bad+': pass', 'match x:\n case {'+bad+':y}: pass',
        'match x:\n case C('+bad+'): pass',
        'def f(x='+bad+'): pass', 'def f(*,x='+bad+'): pass',
        'def f(x:'+bad+'): pass', 'def f(*args:'+bad+'): pass',
        'def f(**kw:'+bad+'): pass', 'def f()->'+bad+': pass',
        'async def f(x='+bad+'): pass', 'async def f(*,x='+bad+'): pass',
        'async def f(x:'+bad+'): pass', 'async def f()->'+bad+': pass',
        '@'+bad+'\ndef f(): pass', '@'+bad+'\nasync def f(): pass',
        '@'+bad+'\nclass C: pass', 'class C('+bad+'): pass',
        'class C(metaclass='+bad+'): pass', 'type A = '+bad,
    ]
    for operator in ['+=','-=','*=','/=','//=','%=','@=','**=','<<=','>>=','|=','&=','^=']:
        sources.append('x '+operator+' '+bad)
    for header in ['def f','async def f','class C','type A']:
        suffix = '= int' if header=='type A' else ': pass' if header=='class C' else '(): pass'
        for params in ['T: '+bad, 'T: ('+bad+',int)', 'T='+bad, '*Ts='+bad, '**P='+bad]:
            sources.append(header+'['+params+']'+suffix)
    check_sources(run_cli, ['async def wrapper():\n '+source.replace('\n','\n ') for source in sources])


def test_error_precedence_inside_second_pass_actions(run_cli):
    bad = r"'\q'"
    templates = ['f(x={} for x in [])', 'f(0,x={} for x in [])',
                 'f(0,{} for x in [])',
                 '{{*{}:1}}', '{{**{}:1}}', '{{1:*{}}}', '{{1:**{}}}',
                 '{{0:0,1:*{}}}', '{{0:0,1:**{}}}',
                 'if x={}: pass', 'if x+y={}: pass',
                 'assert x={}', 'assert x,y={}',
                 'assert x:={}', 'assert x,y:={}',
                 '[{} {}]', "'start' {} 'end'", 'with {} as 1: pass',
                 'try: pass\nexcept ValueError as {}: pass',
                 'try: pass\nexcept* ValueError as {}: pass',
                 'match x:\n case 1 as {}: pass']
    expected = {
        '{{0:0,1:*{}}}': 'cannot use a starred expression in a dictionary value',
        '{{0:0,1:**{}}}': 'cannot use dict unpacking in a dictionary value',
        'if x={}: pass': "invalid syntax. Maybe you meant '==' or ':=' instead of '='?",
        'if x+y={}: pass': "cannot assign to expression here. Maybe you meant '==' instead of '='?",
        'assert x={}': "cannot assign to name here. Maybe you meant '==' instead of '='?",
        'assert x,y={}': "cannot assign to name here. Maybe you meant '==' instead of '='?",
        'assert x:={}': 'cannot use named expression without parentheses here',
        'assert x,y:={}': 'cannot use named expression without parentheses here',
        'try: pass\nexcept ValueError as {}: pass': 'cannot use except statement with literal',
        'try: pass\nexcept* ValueError as {}: pass': 'cannot use except* statement with literal',
        'match x:\n case 1 as {}: pass': 'cannot use literal as pattern target',
    }
    check_sources(run_cli, [template.format(bad,bad) for template in templates],
                  {template.format(bad):message for template,message in expected.items()})
