import textwrap

import pytest


PROGRAMS = [
    r'''
    import math as m
    from collections import deque as D
    assert (0x_FF, 0O_17, 0b_101, 1_000, 00_0, .25, 1., 1.e+2, 1E-2, 2j, 0j) == (255, 15, 5, 1000, 0, .25, 1., 100., .01, 2j, 0j)
    a = b = 3
    a += 2; a -= 1; a *= 2; a //= 2; a %= 3; a **= 2
    a <<= 2; a >>= 1; a |= 3; a &= 7; a ^= 1; a /= 2
    assert a == 1
    assert ~1 == -2 and -a == -1 and +a == 1
    assert (True or False) and not False and 1 < 2 <= 3 != 4
    assert 1 in [1] and 2 not in [1] and None is None and [] is not None
    x, *ys, z = range(5)
    assert (x, ys, z) == (0, [1, 2, 3], 4)
    d = {'a': 1, **{'b': 2}}; d['a'] += 2; del d['b']
    assert d == {'a': 3}
    l = [0, *range(3), 4]; l[1:3] = [8]; del l[::2]
    assert l == [8, 4]
    assert {1, *[2, 3]} == {1, 2, 3}
    assert (1, *[2, 3]) == (1, 2, 3)
    assert (lambda x=2, /, *, y=3: x+y)() == 5
    assert D([1]).pop() == 1 and m.sqrt(4) == 2
    assert (a if a else 10) == 1
    assert (b := 9) == 9
    del x, ys, z
    ''',
    r'''
    log = []
    def deco(f):
        log.append(f.__name__)
        return f
    @deco
    def outer(a: int=1, /, b=2, *args, c: str='x', **kwargs) -> tuple:
        n = 0
        def inner(step=1):
            nonlocal n
            n += step
            return n
        return inner, (a,b,args,c,kwargs)
    f, values = outer(3, 4, 5, c='y', d=6)
    assert values == (3,4,(5,),'y',{'d':6}) and (f(), f(3)) == (1,4)
    assert log == ['outer']
    value = 1
    def change():
        global value
        value = 8
    change(); assert value == 8
    class Base:
        k = 2
        def method(self): return self.k
    @deco
    class Child(Base, metaclass=type):
        'doc'
        __private = 4
        field: int = 7
        def method(self): return super().method() + self.__private
        def klass(self): return __class__
    assert Child().method() == 6 and Child().klass() is Child
    assert Child.__annotations__ == {'field': int}
    assert log == ['outer', 'Child']
    ''',
    r'''
    def gen():
        yield 0
        result = yield from [1,2]
        assert result is None
        return 9
    g = gen(); assert [next(g),next(g),next(g)] == [0,1,2]
    try: next(g)
    except StopIteration as e: assert e.value == 9
    else: raise AssertionError
    xs = [i*j for i in range(4) if i%2 for j in range(3) if j]
    assert xs == [1,2,3,6]
    assert {i*i for i in range(3)} == {0,1,4}
    assert {i: i+1 for i in range(2)} == {0:1,1:2}
    assert list(i+1 for i in range(2)) == [1,2]
    out = []
    for i in range(4):
        if i == 1: continue
        if i == 3: break
        out.append(i)
    else: out.append(99)
    assert out == [0,2]
    for i in []: pass
    else: out.append(3)
    n = 3
    while n:
        n -= 1
        if n == 2: continue
        out.append(n)
    else: out.append(4)
    while True:
        break
    assert out == [0,2,3,1,0,4]
    ''',
    r'''
    from contextlib import contextmanager
    log = []
    @contextmanager
    def cm(n):
        log.append(n)
        try: yield n
        finally: log.append(-n)
    def work():
        with cm(1) as x, cm(2) as y:
            try:
                raise ValueError('v')
            except (ValueError, TypeError) as e:
                assert str(e) == 'v'
                return x+y
            else: return 0
            finally: log.append(3)
    assert work() == 3 and log == [1,2,3,-2,-1]
    try:
        try: raise KeyError('k')
        except KeyError: raise RuntimeError('r') from None
    except RuntimeError as e: assert e.__suppress_context__
    try:
        raise ExceptionGroup('eg', [ValueError('a'), TypeError('b')])
    except* ValueError as e: log.append(len(e.exceptions))
    except* TypeError as e: log.append(len(e.exceptions))
    assert log[-2:] == [1,1]
    for i in range(3):
        try:
            if i == 0: continue
            if i == 1: break
        finally: log.append(i)
    assert log[-2:] == [0,1]
    ''',
    r'''
    import asyncio
    class CM:
        async def __aenter__(self): return 5
        async def __aexit__(self, *exc): return False
    async def agen():
        for i in range(3): yield i
    async def main():
        async with CM() as v:
            values = [i async for i in agen() if i]
            mapping = {i:i+1 async for i in agen()}
            aset = {i async for i in agen()}
            assert [i async for i in (j async for j in agen())] == [0,1,2]
        async for i in agen():
            if i == 1: continue
            if i == 2: break
        else: raise AssertionError
        async for i in agen(): pass
        else: v += 1
        async def ready(): return None
        await ready()
        return v, values, mapping, aset
    assert asyncio.run(main()) == (6,[1,2],{0:1,1:2,2:3},{0,1,2})
    ''',
    r'''
    class Point:
        __match_args__ = ('x', 'y')
        def __init__(self,x,y): self.x=x; self.y=y
    def classify(x):
        match x:
            case None: return 'none'
            case True: return 'true'
            case 3 | 4 as n: return n
            case [1, *rest, 9] if rest: return rest
            case {'a': v, **rest}: return v, rest
            case Point(1, y=z): return z
            case (a,b): return a+b
            case _: return 'other'
    assert [classify(x) for x in [None,True,3,4,[1,2,3,9],{'a':2,'b':3},Point(1,8),(5,6),'q']] == ['none','true',3,4,[2,3],(2,{'b':3}),8,11,'other']
    def complex_match(x):
        match x:
            case -1: return 1
            case 1+2j: return 2
            case []: return 3
            case {}: return 4
    assert [complex_match(x) for x in [-1,1+2j,[],{}]] == [1,2,3,4]
    ''',
    r'''
    type Pair[T] = tuple[T, T]
    type Default[T = int] = list[T]
    type Variadic[*Ts] = tuple[*Ts]
    type CallableAlias[**P] = P
    def identity[T: (int, str)](x: T) -> T: return x
    class Box[T: int]:
        item: T
        type Items = list[T]
        def __init__(self, item: T): self.item = item
    assert Pair[int].__origin__ is Pair
    assert Pair.__value__ == tuple[Pair.__type_params__[0],Pair.__type_params__[0]]
    assert Default.__type_params__[0].__default__ is int
    assert identity(2) == 2 and identity.__type_params__[0].__constraints__ == (int,str)
    assert Box(3).item == 3 and Box.__type_params__[0].__bound__ is int
    assert Box.__annotations__['item'] is Box.__type_params__[0]
    assert Box.Items.__value__ == list[Box.__type_params__[0]]
    ''',
    r"""
    x, w, p = 12, 6, 2
    assert f'{x=}' == 'x=12'
    assert f'{x!s:>{w}}' == '    12'
    assert f'{x!r}' == '12' and f'{"é"!a}' == "'\\xe9'"
    assert f'{1.234:{w}.{p}f}' == '  1.23'
    assert f'{{{x}}}' == '{12}'
    assert rf'\n{x}' == r'\n12'
    assert f'{f"{x}"}' == '12'
    assert f'''{(
        x # comment within interpolation
        + 1
    )=}''' == '(\n    x \n    + 1\n)=13'
    assert 'a' 'b' f'{x}' 'c' == 'ab12c'
    assert b'a' br'\n' == br'a\n'
    assert u'ü' == 'ü'
    tpl = t'a{x!r:>{w}}b'
    assert tpl.strings == ('a','b')
    i, = tpl.interpolations
    assert (i.value,i.expression,i.conversion,i.format_spec) == (12,'x','r','>6')
    assert (t'{x=}' t'!').strings == ('x=', '!')
    assert rt'\n{x}'.strings == (r'\n','')
    """,
]


@pytest.mark.parametrize('source', PROGRAMS)
def test_language_programs(run_cli, source):
    result = run_cli('-c', textwrap.dedent(source) + '\nprint("verified")\n')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''


def test_compile_modes_and_ast_roundtrip(run_cli):
    result = run_cli('-c', r'''
import ast, dis, inspect
tree = ast.parse('x = 1 + 2\n', type_comments=True)
assert ast.dump(tree) == "Module(body=[Assign(targets=[Name(id='x', ctx=Store())], value=BinOp(left=Constant(value=1), op=Add(), right=Constant(value=2)))])"
ns = {}; exec(compile(tree, '<tree>', 'exec'), ns); assert ns['x'] == 3
assert eval(compile('2 + 3 ', '<eval>', 'eval')) == 5
exec(compile('v = 6\n', '<single>', 'single'), ns); assert ns['v'] == 6
assert ast.literal_eval("{'a': [1, -2, 3+4j]}") == {'a':[1,-2,3+4j]}
assert isinstance(compile('x=1', '<ast>', 'exec', ast.PyCF_ONLY_AST), ast.Module)
assert isinstance(compile('1+2', '<ast>', 'eval', ast.PyCF_ONLY_AST), ast.Expression)
assert isinstance(compile('x=1', '<ast>', 'single', ast.PyCF_ONLY_AST), ast.Interactive)
code = compile('await f()', '<async>', 'exec', ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
assert code.co_flags & inspect.CO_COROUTINE
assert list(dis.get_instructions(compile('1+2', '<fold>', 'eval')))[1].argval == 3
assert compile('1+2', '<fold>', 'eval').co_consts == (1,)
print('verified')
''')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'verified\n'
    assert result.stderr == ''
