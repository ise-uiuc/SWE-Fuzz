def checked(run_cli,code):
    result=run_cli('-c',code+'\nprint("verified")\n')
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr


def test_starred_comprehensions_and_generator_unpacking(run_cli):
    checked(run_cli,r'''
data=[[],[1,2],[2,3]]
assert [*x for x in data]==[1,2,2,3]
assert {*x for x in data}=={1,2,3}
assert tuple((*x for x in data))==(1,2,2,3)
assert {**x for x in [{'a':1},{'a':2,'b':3},{}]}=={'a':2,'b':3}
assert [*range(y) for x in [1,2] for y in [x] if y>0]==[0,0,1]
assert {*range(y) for x in [1,2] for y in [x] if y>0}=={0,1}
assert {**dict.fromkeys(range(y),y) for x in [1,2] for y in [x]}=={0:2,1:2}
def factory():
    n=7
    return (*[n,x] for x in range(2))
assert tuple(factory())==(7,0,7,1)
log=[]
def iterable(x):
    log.append(x)
    yield x
    yield x+10
[*iterable(x) for x in range(3)]
assert log==[0,1,2]
log.clear()
[log.append(x) for x in range(3)]
assert log==[0,1,2]
for expr,message in [('[*1 for x in [1]]',"Value after * must be an iterable, not int"),
                     ('{**1 for x in [1]}',"'int' object is not a mapping")]:
    try: eval(expr)
    except TypeError as e: assert str(e)==message
    else: raise AssertionError('invalid unpacked object accepted')
''')


def test_async_unpacking_comprehensions_and_nested_iterators(run_cli):
    checked(run_cli,r'''
import asyncio
async def values():
    for i in range(3): yield [i,i+10]
async def mappings():
    for i in range(3): yield {'x':i,str(i):i}
async def scalar():
    for i in range(3): yield i
async def main():
    assert [*x async for x in values()]==[0,10,1,11,2,12]
    assert {*x async for x in values()}=={0,1,2,10,11,12}
    assert {**x async for x in mappings()}=={'x':2,'0':0,'1':1,'2':2}
    assert [x async for x in (*v async for v in values())]==[0,10,1,11,2,12]
    assert [(i,j) async for i in scalar() if i>0 async for j in scalar() if j==2]==[(1,2),(2,2)]
    assert [*range(i) for outer in [0,1] async for i in scalar() if i>0]==[0,0,1,0,0,1]
    assert [*range(i) async for i in scalar() for j in [0] if i>0]==[0,0,1]
    log=[]
    [*range(log.append(i) or i) async for i in scalar()]
    assert log==[0,1,2]
    assert {i:j for i in [1,2] async for j in scalar()}=={1:2,2:2}
asyncio.run(main())
''')


def test_comprehension_cells_inside_annotation_scopes(run_cli):
    checked(run_cli,r'''
import annotationlib
def outer():
    n=4
    class C:
        n=7
        type A = [n+i for i in range(2)]
        type B[T] = [(T,n+i) for i in range(2)]
        x: [n+i for i in range(2)]
        def method(self,v:[n+i for i in range(2)]): return v
    return C
C=outer()
assert C.A.__value__==[4,5]
assert C.B.__value__==[(C.B.__type_params__[0],4),(C.B.__type_params__[0],5)]
assert C.__annotations__=={'x':[4,5]}
assert C.method.__annotations__=={'v':[4,5]}
def comp():
    xs=[lambda:i for i in range(3)]
    del i
    return xs
try: comp()
except UnboundLocalError as e: assert 'cannot access local variable' in str(e)
else: raise AssertionError('comprehension leaked its iteration variable')
''')
