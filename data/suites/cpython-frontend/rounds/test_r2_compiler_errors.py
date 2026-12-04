def checked(run_cli,code):
    result=run_cli('-W','error::SyntaxWarning','-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_codegen_expression_error_propagation(run_cli):
    checked(run_cli,r'''
bad='(1)()'
expressions=[bad+' and x', 'x or '+bad, bad+'+x', 'x+'+bad, '-'+bad,
 'lambda x='+bad+': x','lambda *,x='+bad+': x','lambda: '+bad,
 'x if '+bad+' else y', bad+' if x else y', 'x if y else '+bad,
 '{'+bad+':x}', '{x:'+bad+'}', '{**'+bad+'}', '{'+bad+'}',
 bad+' < x', 'x < '+bad, bad+'()', 'f('+bad+')', 'f(x='+bad+')',
 bad+'.x', bad+'[x]', 'x['+bad+']', 'x['+bad+':]', 'x[:'+bad+']',
 'x[::'+bad+']', '[*'+bad+']', '('+bad+',)', '['+bad+']',
 'f"{'+bad+'}"', 'f"{x:{'+bad+'}}"', 't"{'+bad+'}"', 't"{x:{'+bad+'}}"',
 '[x for x in '+bad+']', '{x for x in '+bad+'}', '{x:x for x in '+bad+'}',
 '(x for x in '+bad+')', '['+bad+' for x in y]',
 '{'+bad+' for x in y}', '{x:'+bad+' for x in y}',
 '('+bad+' for x in y)', '[x for x in y if '+bad+']',
 '[x for x in y for z in '+bad+']',
]
for expression in expressions:
    try: compile('def f():\n return '+expression,'warning.py','exec')
    except SyntaxError as e: assert e.msg=="'int' object is not callable; perhaps you missed a comma?", (expression,e.msg)
    else: raise AssertionError(expression)
for expression in ['(yield '+bad+')','(yield from '+bad+')','await '+bad]:
    source=('async ' if expression.startswith('await') else '')+'def f():\n '+expression
    try: compile(source,'warning.py','exec')
    except SyntaxError as e: assert e.msg=="'int' object is not callable; perhaps you missed a comma?", (source,e.msg)
    else: raise AssertionError(source)
''')


def test_codegen_statement_error_propagation(run_cli):
    checked(run_cli,r'''
bad='(1)()'
sources=[
 'def f(x='+bad+'): pass','def f(*,x='+bad+'): pass',
 '@'+bad+'\ndef f(): pass','@'+bad+'\nclass C: pass',
 'class C('+bad+'): pass','class C(metaclass='+bad+'): pass',
 'def f():\n return '+bad,'x='+bad,'x.a='+bad,'x[0]='+bad,
 'x+='+bad,'x.a+='+bad,'x[0]+='+bad,'x[1:2]+='+bad,
 'del ('+bad+'.x)','del x['+bad+']',
 'for x in '+bad+': pass','for x in []:\n '+bad,
 'for x in []: pass\nelse:\n '+bad,
 'while '+bad+': pass','while x:\n '+bad,
 'while x: pass\nelse:\n '+bad,'if '+bad+': pass',
 'if x:\n '+bad,'if x: pass\nelse:\n '+bad,
 'match '+bad+':\n case _: pass','match x:\n case _ if '+bad+': pass',
 'match x:\n case _:\n  '+bad,'raise '+bad,'raise x from '+bad,
 'assert '+bad,'assert x,'+bad,
 'try:\n '+bad+'\nexcept: pass','try: pass\nexcept '+bad+': pass',
 'try: pass\nexcept:\n '+bad,'try: pass\nexcept: pass\nelse:\n '+bad,
 'try: pass\nfinally:\n '+bad,'try:\n '+bad+'\nexcept* Exception: pass',
 'try: pass\nexcept* '+bad+': pass','try: pass\nexcept* Exception:\n '+bad,
 'try: pass\nexcept* Exception: pass\nelse:\n '+bad,
 'try: pass\nexcept* Exception: pass\nfinally:\n '+bad,
 'with '+bad+': pass','with x:\n '+bad,
 'async def f(x='+bad+'): pass','async def f(*,x='+bad+'): pass',
 '@'+bad+'\nasync def f(): pass','async def f():\n '+bad,
 'async def f():\n async with '+bad+': pass',
 'async def f():\n async with x:\n  '+bad,
 'async def f():\n async for x in '+bad+': pass',
 'async def f():\n async for x in y:\n  '+bad,
 'async def f():\n async for x in y: pass\n else:\n  '+bad,
]
for source in sources:
    try: compile(source,'warning.py','exec')
    except SyntaxError as e: assert e.msg=="'int' object is not callable; perhaps you missed a comma?", (source,e.msg)
    else: raise AssertionError(source)
''')
