"""Second-pass parser diagnostics remain intact after allocation failures."""

import pytest


CASES = [
    ('f(**kw,*args)', 'iterable argument unpacking follows keyword argument unpacking'),
    ('f(x for x in xs, y for y in ys)', 'Generator expression must be parenthesized'),
    ('f(x=1 for x in xs)', "invalid syntax. Maybe you meant '==' or ':=' instead of '='?"),
    ('f(1,x=)', 'expected argument value expression'),
    ('f(1,x for x in xs)', 'Generator expression must be parenthesized'),
    ('["a" value "b"]', 'invalid syntax. Is this intended to be part of the string?'),
    ('[1 2]', 'invalid syntax. Perhaps you forgot a comma?'),
    ('1 if x', "expected 'else' after 'if' expression"),
    ('1 if x else', "expected expression after 'else', but statement is given"),
    ('continue if x else y', "expected expression before 'if', but statement is given"),
    ('[x]: int', 'only single target (not list) can be annotated'),
    ('x,y: int', 'only single target (not tuple) can be annotated'),
    ('1: int', 'illegal target for annotation'),
    ('a=b=1=2', 'cannot assign to literal'),
    ('def f():\n yield 1=2', 'assignment to yield expression not possible'),
    ('{**x if y else z}', 'invalid double starred expression. Did you forget to wrap the conditional expression in parentheses?'),
    ('{*x:1}', 'cannot use a starred expression in a dictionary key'),
    ('{**x:1}', 'cannot use dict unpacking in a dictionary key'),
    ('{1:*x}', 'cannot use a starred expression in a dictionary value'),
    ('{1:**x}', 'cannot use dict unpacking in a dictionary value'),
    ('{1:2,3}', "':' expected after dictionary key"),
    ('{1:2,3:*x}', 'cannot use a starred expression in a dictionary value'),
    ('{1:2,3:**x}', 'cannot use dict unpacking in a dictionary value'),
    ('{1:2,3:}', "expression expected after dictionary key and ':'"),
    ('async with (x as y,)\n pass', "expected ':'"),
    ('async with (x,y):\npass', "expected an indented block after 'with' statement on line 1"),
    ('try: pass\nexcept ValueError as x.y: pass', 'cannot use except statement with attribute'),
    ('try: pass\nexcept* ValueError as x.y: pass', 'cannot use except* statement with attribute'),
    ('try: pass\nexcept* ValueError as e\n pass', "expected ':'"),
]
for operator in ['+=','-=','*=','/=','//=','%=','**=','<<=','>>=','&=','|=','^=','@=']:
    CASES.append(('(x,y) '+operator+' 1', "'tuple' is an illegal expression for augmented assignment"))
for prefix in ['f', 't']:
    for field, message in [
        ('{=}', "valid expression required before '='"),
        ('{!r}', "valid expression required before '!'"),
        ('{:x}', "valid expression required before ':'"),
        ('{}', "valid expression required before '}'"),
        ('{;}', "expecting a valid expression after '{'"),
        ('{x;}', "expecting '=', or '!', or ':', or '}'"),
        ('{x=;}', "expecting '!', or ':', or '}'"),
        ('{x!1}', 'invalid conversion character'),
        ('{x=!}', 'missing conversion character'),
        ('{x!r;}', "expecting ':' or '}'"),
        ('{x!r:spec', "expecting '}', or format specs"),
        ('{x=', "expecting '}'"),
        ('{lambda x: x}', 'lambda expressions are not allowed without parentheses'),
    ]:
        CASES.append((prefix + repr(field), prefix + '-string: ' + message))


@pytest.mark.parametrize('source,message', CASES)
def test_second_pass_allocation_failure_recovery(run_cli, tmp_path, source, message):
    result = run_cli('-c', f'''
import ast, _testcapi, resource
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
source={source!r}
compile('answer=42','warmup.py','exec')
for offset in range(850):
    try: _testcapi.call_with_nomemory(offset,offset+1,compile,source,'second_pass.py','exec')
    except MemoryError as e: assert str(e)==''
    except SyntaxError as e:
        assert e.msg=={message!r},(offset,e.msg)
        assert e.filename=='second_pass.py'
    else: raise AssertionError('invalid source compiled')
try: compile(source,'second_pass.py','exec')
except SyntaxError as e: assert e.msg=={message!r}
else: raise AssertionError('diagnostic lost')
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''', cwd=tmp_path, timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
