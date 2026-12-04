import pytest


def checked(run_cli, source, *args):
    result = run_cli(*args, '-c', source + '\nprint("verified")\n')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'verified\n', ''), result.stderr


@pytest.mark.parametrize('future', [False, True])
def test_annotations_in_conditional_class_blocks(run_cli, future):
    source = r'''
import annotationlib
from contextlib import nullcontext
def make(flag):
    class C:
        base = int
        always: base
        if flag:
            yes: str = 'y'
        else:
            no: bytes = b'n'
        for i in range(2):
            loop: float
        else:
            loop_else: complex
        while False:
            skipped: Missing
        else:
            while_else: bool
        with nullcontext():
            context: tuple
        try:
            raise ValueError
        except ValueError:
            caught: list
        else:
            uncaught: Missing
        finally:
            final: dict
        try:
            raise ExceptionGroup('g', [TypeError()])
        except* TypeError:
            group: set
        match flag:
            case True:
                matched: frozenset
            case False:
                other: bytearray
        if False:
            __private: Missing
        __private: int
    return C
for flag in [False, True]:
    C = make(flag)
    expected = dict(always=int, loop=float, loop_else=complex, while_else=bool,
                    context=tuple, caught=list, final=dict, group=set, _C__private=int)
    expected.update({'yes':str, 'matched':frozenset} if flag else {'no':bytes, 'other':bytearray})
    if FUTURE:
        expected = {k: ('base' if k=='always' else v.__name__) for k,v in expected.items()}
    assert C.__annotations__ == expected, C.__annotations__
    assert annotationlib.get_annotations(C) == expected
'''.replace('FUTURE', repr(future))
    if future:
        source = 'from __future__ import annotations\n' + source
    checked(run_cli, source)


def test_unvalued_attribute_and_subscript_annotations(run_cli):
    checked(run_cli, r'''
events=[]
class C: pass
obj=C()
def object_value(): events.append('object'); return obj
def sequence_value(): events.append('sequence'); return [0,1,2,3]
def index(): events.append('index'); return 0
def lo(): events.append('lo'); return 1
def hi(): events.append('hi'); return 3
def step(): events.append('step'); return 1
object_value().field: Missing
sequence_value()[index()]: Missing
sequence_value()[lo():hi()]: Missing
sequence_value()[lo():hi():step()]: Missing
sequence_value()[index(),lo():hi(),::step()]: Missing
(obj): Missing
assert events==['object','sequence','index','sequence','lo','hi','sequence','lo','hi','step',
                'sequence','index','lo','hi','step'],events
assert not hasattr(obj,'field')
assert '__annotate__' not in globals()
def f():
    object_value().field: Missing
    sequence_value()[index()]: Missing
f()
assert events[-3:]==['object','sequence','index']
''')


@pytest.mark.parametrize('target', ['(1)().field', '(1)()[0]', 'obj[(1)()]',
                                   'obj[(1)():]', 'obj[:(1)()]', 'obj[::(1)()]',
                                   'obj[0, (1)():2]'])
def test_unvalued_annotation_codegen_failures(run_cli, target):
    checked(run_cli, f'''
try: compile({(target+': int')!r}, 'annotation.py', 'exec')
except SyntaxError as e:
    assert e.msg=="'int' object is not callable; perhaps you missed a comma?",e.msg
else: raise AssertionError('warning accepted')
''', '-W', 'error::SyntaxWarning')


def test_generic_scope_error_propagation(run_cli):
    checked(run_cli, r'''
for header in ['def f', 'async def f', 'class C', 'type A']:
    suffix = ' = int' if header=='type A' else ': pass' if header=='class C' else '(): pass'
    for params,message in [
        ('T,T',"duplicate type parameter 'T'"),
        ('T,**T',"duplicate type parameter 'T'"),
        ('T = int, U',"non-default type parameter 'U' follows default type parameter"),
        ('__debug__','cannot assign to __debug__'),
        ('*__debug__','cannot assign to __debug__'),
        ('**__debug__','cannot assign to __debug__'),
    ]:
        source=header+'['+params+']'+suffix
        try: compile(source,'generic.py','exec')
        except SyntaxError as e: assert e.msg==message,(source,e.msg)
        else: raise AssertionError(source)
    for expr,kind in [('(yield 1)','yield'), ('(yield from [])','yield'),
                      ('await f()','await'), ('(x:=int)','named')]:
        for params,scope in [('T: '+expr,'TypeVar bound'), ('T: ('+expr+',int)','TypeVar constraint'),
                             ('T = '+expr,'TypeVar default'), ('*Ts = '+expr,'TypeVarTuple default'),
                             ('**P = '+expr,'ParamSpec default')]:
            source=header+'['+params+']'+suffix
            try: compile(source,'generic.py','exec')
            except SyntaxError as e: assert e.msg==kind+' expression cannot be used within a '+scope,(source,e.msg)
            else: raise AssertionError(source)
''')
