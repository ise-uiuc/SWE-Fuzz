"""Check pattern actions and second-pass diagnostics near native stack limits."""

import pytest


PATTERNS = [
    ('1', 'MatchValue(value=Constant(value=1))'),
    ('-1', 'MatchValue(value=UnaryOp(op=USub(), operand=Constant(value=1)))'),
    ('1+2j', 'MatchValue(value=BinOp(left=Constant(value=1), op=Add(), right=Constant(value=2j)))'),
    ('-1-2j', 'MatchValue(value=BinOp(left=UnaryOp(op=USub(), operand=Constant(value=1)), op=Sub(), right=Constant(value=2j)))'),
    ('None', 'MatchSingleton(value=None)'),
    ('True', 'MatchSingleton(value=True)'),
    ('False', 'MatchSingleton(value=False)'),
    ('"s"', "MatchValue(value=Constant(value='s'))"),
    ('Color.red', "MatchValue(value=Attribute(value=Name(id='Color'), attr='red'))"),
    ('[]', 'MatchSequence()'),
    ('(a,b)', "MatchSequence(patterns=[MatchAs(name='a'), MatchAs(name='b')])"),
    ('{**rest}', "MatchMapping(rest='rest')"),
    ('{1:a}', "MatchMapping(keys=[Constant(value=1)], patterns=[MatchAs(name='a')])"),
    ('Point()', "MatchClass(cls=Name(id='Point'))"),
    ('Point(a)', "MatchClass(cls=Name(id='Point'), patterns=[MatchAs(name='a')])"),
    ('Point(y=b)', "MatchClass(cls=Name(id='Point'), kwd_attrs=['y'], kwd_patterns=[MatchAs(name='b')])"),
    ('Point(a,y=b)', "MatchClass(cls=Name(id='Point'), patterns=[MatchAs(name='a')], kwd_attrs=['y'], kwd_patterns=[MatchAs(name='b')])"),
]

INVALID = [
    ('assert x=y', "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ('assert x,y=z', "cannot assign to name here. Maybe you meant '==' instead of '='?"),
    ('assert x:=y', 'cannot use named expression without parentheses here'),
    ('assert x,y:=z', 'cannot use named expression without parentheses here'),
    ('def f(/,x): pass', 'at least one parameter must precede /'),
    ('def f(a,/,b,/): pass', '/ may appear only once'),
    ('def f(a=1,b): pass', 'parameter without a default follows parameter with a default'),
    ('def f((a,b)): pass', 'Function parameters cannot be parenthesized'),
    ('lambda /,x: 1', 'at least one parameter must precede /'),
    ('lambda a,/,b,/: 1', '/ may appear only once'),
    ('lambda a=1,b: 1', 'parameter without a default follows parameter with a default'),
    ('lambda (a,b): 1', 'Lambda expression parameters cannot be parenthesized'),
    ('def f(*args=1): pass', 'var-positional parameter cannot have default value'),
    ('def f(**kw=1): pass', 'var-keyword parameter cannot have default value'),
    ('with x,: pass', "the last 'with' item has a trailing comma"),
    ('with (x,y)\n pass', "expected ':'"),
    ('try:\n pass', "expected 'except' or 'finally' block"),
    ('try: pass\nexcept ValueError,TypeError as e: pass', "multiple exception types must be parenthesized when using 'as'"),
    ('try: pass\nexcept* ValueError,TypeError as e: pass', "multiple exception types must be parenthesized when using 'as'"),
    ('match x:\n case {1+2:a}: pass', 'imaginary number required in complex literal'),
    ('match x:\n case Point(1+2): pass', 'imaginary number required in complex literal'),
]


@pytest.mark.parametrize('header', ['def f():', 'class C:', 'if True:'])
@pytest.mark.parametrize('base_stack_size', range(131072, 262144, 32768))
def test_pattern_and_diagnostic_stack_recovery(run_cli, header, base_stack_size):
    result = run_cli('-c', rf'''
import ast, re, threading, traceback
patterns={PATTERNS!r}
invalid={INVALID!r}
for pattern,expected in patterns:
    tree=ast.parse('match subject:\n case '+pattern+': pass')
    assert ast.dump(tree.body[0].cases[0].pattern)==expected
failures=[]
counts=[0,0]
stack_error=re.compile(r'Stack overflow \(used [0-9]+ kB\)( while calling a Python object|during  ast construction| during compilation)?')
def worker():
    try:
        for depth in range(96):
            before=counts.copy()
            prefix=''.join(' '*i+{header!r}+'\n' for i in range(depth))
            for pattern,expected in patterns:
                leaf='match subject:\n case '+pattern+': pass'
                source=prefix+'\n'.join(' '*depth+line for line in leaf.splitlines())
                try:
                    code=compile(source,'stack_patterns.py','exec')
                    assert (code.co_filename,code.co_name)==('stack_patterns.py','<module>')
                    counts[0]+=1
                except MemoryError as e:
                    assert str(e)=='Parser stack overflowed - Python source too complex to parse'
                except RecursionError as e:
                    assert stack_error.fullmatch(str(e)),str(e)
            for leaf,message in invalid:
                source=prefix+'\n'.join(' '*depth+line for line in leaf.splitlines())
                try: compile(source,'stack_diagnostics.py','exec')
                except MemoryError as e:
                    assert str(e)=='Parser stack overflowed - Python source too complex to parse'
                except RecursionError as e:
                    assert stack_error.fullmatch(str(e)),str(e)
                except SyntaxError as e:
                    assert (e.msg,e.filename)==(message,'stack_diagnostics.py'),(depth,leaf,e.msg)
                    counts[1]+=1
                else: raise AssertionError('invalid grammar accepted')
            if counts==before: break
        assert eval(compile('6*7','recovered.py','eval'))==42
    except BaseException as e: failures.append(e)
for size in range({base_stack_size},{base_stack_size}+32768,16384):
    threading.stack_size(size)
    thread=threading.Thread(target=worker)
    thread.start()
    thread.join()
assert failures==[],[traceback.format_exception(e) for e in failures]
assert counts[0]>=2*len(patterns) and counts[1]>=2*len(invalid),counts
print('verified')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
