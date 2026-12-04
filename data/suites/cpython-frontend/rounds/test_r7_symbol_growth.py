"""Symbol analysis must recover when growing sets of bindings and closures."""

import pytest


@pytest.mark.parametrize('width', [5, 12, 32, 80])
@pytest.mark.parametrize('kind', ['globals', 'nonlocals', 'cells', 'generic_class', 'comprehension'])
def test_symbol_table_growth_recovery(run_cli, tmp_path, width, kind):
    result=run_cli('-c', rf'''
import _symtable, _testcapi, resource, symtable
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
width={width}
kind={kind!r}
names=['binding_'+str(i) for i in range(width)]
bindings='\n'.join(name+'='+str(i) for i,name in enumerate(names))
values=','.join(names)
if kind=='globals':
    body='global '+values+'\n'+bindings+'\ndef inner():\n global '+values+'\n return ('+values+',)\nreturn inner'
elif kind=='nonlocals':
    body=bindings+'\ndef inner():\n nonlocal '+values+'\n '+names[0]+'+=1\n return ('+values+',)\nreturn inner'
elif kind=='cells':
    body=bindings+'\ndef middle():\n def inner():\n  return ('+values+',)\n return inner\nreturn middle()'
elif kind=='generic_class':
    params=','.join('__T'+str(i)+'=int' for i in range(width))
    types=','.join('__T'+str(i) for i in range(width))
    body='class Box['+params+']:\n type Alias=tuple['+types+']\nreturn Box'
else:
    body=bindings+'\nitems=[lambda: ('+values+',) for binding_0 in range(2)]\ndef sibling():\n return ('+values+',)\nreturn items,sibling'
source='def outer():\n'+''.join(' '+line+'\n' for line in body.splitlines())
baseline=_symtable.symtable(source,'symbol_growth.py','exec')
assert baseline.name=='top'
assert set(baseline.symbols)==({{'outer',*names}} if kind=='globals' else {{'outer'}})
assert [child.name for child in baseline.children]==['__annotate__','outer']
def snapshot(table):
    return table.name,table.type,table.lineno,table.symbols,[snapshot(child) for child in table.children]
expected=snapshot(baseline)
errors=successes=0
for offset in range(3500):
    try: table=_testcapi.call_with_nomemory(offset,offset+1,_symtable.symtable,source,'symbol_growth.py','exec')
    except MemoryError as e:
        assert str(e)==''
        errors+=1
    else:
        assert snapshot(table)==expected
        successes+=1
assert errors>0 and successes>0,(errors,successes)
ns={{}}
exec(compile(source,'symbol_growth.py','exec'),ns)
value=ns['outer']()
if kind=='generic_class':
    assert [p.__name__ for p in value.__type_params__]==['__T'+str(i) for i in range(width)]
    assert value.Alias.__value__.__args__==value.__type_params__
elif kind=='comprehension':
    items,sibling=value
    assert [f() for f in items]==[(1,*range(1,width))]*2
    assert sibling()==tuple(range(width))
else:
    assert value()==((1,*range(1,width)) if kind=='nonlocals' else tuple(range(width)))
assert eval(compile('6*7','recovered.py','eval'))==42
print('verified')
''',cwd=tmp_path,timeout=90)
    assert (result.exit_code,result.stdout,result.stderr)==(0,'verified\n',''),result.stderr
