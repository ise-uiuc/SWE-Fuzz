"""Error-reporting grammar runs close to the parser's native stack limit."""

import pytest


@pytest.mark.parametrize('header', ['if x:', 'def f():', 'class C:'])
@pytest.mark.parametrize('stack_size', [131072, 163840, 196608, 229376, 262144])
def test_nested_second_pass_stack_checks(run_cli, header, stack_size):
    result = run_cli('-c', rf'''
import threading
threading.stack_size({stack_size})
cases=[
    ('f(**kw,*args)','iterable argument unpacking follows keyword argument unpacking'),
    ('f(x for x in xs,1)','Generator expression must be parenthesized'),
    ('f(x=1 for x in xs)',"invalid syntax. Maybe you meant '==' or ':=' instead of '='?"),
    ('f(x=)','expected argument value expression'),
    ('[1 2]','invalid syntax. Perhaps you forgot a comma?'),
    ('["a" value "b"]','invalid syntax. Is this intended to be part of the string?'),
    ('{{1:2,3}}',"':' expected after dictionary key"),
    ('{{1:2,3:*x}}','cannot use a starred expression in a dictionary value'),
    ('{{1:2,3:**x}}','cannot use dict unpacking in a dictionary value'),
    ('{{1:2,3:}}',"expression expected after dictionary key and ':'"),
    ('[x]: int','only single target (not list) can be annotated'),
    ('(x,y) += 1',"'tuple' is an illegal expression for augmented assignment"),
]
for prefix in ['f','t']:
    for field,message in [
        ('{{=}}',"valid expression required before '='"),
        ('{{!r}}',"valid expression required before '!'"),
        ('{{:x}}',"valid expression required before ':'"),
        ('{{}}',"valid expression required before '}}'"),
        ('{{;}}',"expecting a valid expression after '{{'"),
        ('{{x;}}',"expecting '=', or '!', or ':', or '}}'"),
        ('{{x=;}}',"expecting '!', or ':', or '}}'"),
        ('{{x!1}}','invalid conversion character'),
        ('{{x!r;}}',"expecting ':' or '}}'"),
    ]:
        cases.append((prefix+repr(field),prefix+'-string: '+message))
errors=[]
checked=[]
diagnostics=[]
def worker():
    try:
        for depth in range(99):
            prefix=''.join(' '*i+{header!r}+'\n' for i in range(depth))
            for leaf,message in cases:
                source=prefix+' '*depth+leaf+'\n'
                try: compile(source,'nested_diagnostic.py','exec')
                except MemoryError as e:
                    assert str(e)=='Parser stack overflowed - Python source too complex to parse'
                except SyntaxError as e:
                    assert e.msg==message,(depth,leaf,e.msg)
                    assert e.filename=='nested_diagnostic.py'
                    diagnostics.append(True)
                else: raise AssertionError('invalid source compiled')
                checked.append(True)
        assert eval(compile('42','recovered.py','eval'))==42
    except BaseException as e: errors.append(e)
thread=threading.Thread(target=worker)
thread.start()
thread.join()
assert errors==[],[(type(e).__name__,str(e)) for e in errors]
assert len(checked)==99*len(cases)
assert len(diagnostics)>=len(cases)
print('verified')
''', timeout=60)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr
