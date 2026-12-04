import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["1251", "1252", "0051", "0151", "0052", "0152", "tracing"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_dynamic_local_and_global_symbols_in_low_optimization_traces(tmp_path, mode, opt):
    code = r'''
function locals_work($key) {
    $a=3;$b=5;${$key}+=2;
    $before=[${$key},isset(${$key}),empty(${$key})];
    $ref=&${$key};$ref*=3;
    $after=[${$key},compact('a','b')];
    unset(${$key});
    return [$before,$after,isset(${$key}),${$key}??99];
}
function globals_work($key) {
    global $$key;
    $$key+=2;$alias=&$$key;$alias*=3;
    return [$$key,isset($$key),empty($$key)];
}
function extracted($key) {
    $a=3;extract(['a'=>7,'b'=>5]);
    $$key+=2;$ref=&$$key;$ref*=3;
    $all=get_defined_vars();
    return [$$key,$all['a'],$all['b'],isset($$key),compact('a','b')];
}
$out=[];
foreach(['a','b'] as $key) {
    for($i=0;$i<80;$i++) $r=locals_work($key);$out[]=$r;
    for($i=0;$i<80;$i++) { $GLOBALS[$key]=3;$r=globals_work($key); }$out[]=$r;
    for($i=0;$i<80;$i++) $r=extracted($key);$out[]=$r;
}
// Top-level symbol access uses a different alias path from function locals.
$key='cell';$cell=1;
for($i=0;$i<80;$i++) {$$key+=2;$r=[$$key,isset($$key),empty($$key)];}
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[5, True, False], [15, {"a": 15, "b": 5}], False, 99],
        [15, True, False], [27, 27, 5, True, {"a": 27, "b": 5}],
        [[7, True, False], [21, {"a": 3, "b": 21}], False, 99],
        [15, True, False], [21, 7, 21, True, {"a": 7, "b": 21}],
        [161, True, False],
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1251", "1252", "0051", "0151", "tracing", "function"])
def test_nested_indirect_array_and_property_writes_through_symbols(tmp_path, mode):
    code = r'''
class Box {public $p=[3,5];}
function work($key) {
    $a=['x'=>new Box];$b=['x'=>new Box];
    ${$key}['x']->p[0]+=2;
    $r=&${$key}['x']->p[1];$r*=3;
    [$u,&$v]=${$key}['x']->p;$v+=4;
    $f='take';$n=$f(${$key}['x']->p[0]);
    return [$a['x']->p,$b['x']->p,$u,$v,$n];
}
function take(&$n) {$n+=3;return $n;}
$out=[];foreach(['a','b'] as $key) {
    for($i=0;$i<80;$i++) $r=work($key);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[8, 19], [3, 5], 5, 19, 8],
        [[3, 5], [8, 19], 5, 19, 8],
    ]
    assert p.stderr == ""
