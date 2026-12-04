import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
    ("1253", "0x7FFEBFFF"), ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"),
    ("1254", "0x7FFEBFFF"), ("1202", "0"), ("function", "0"), ("tracing", "0")])
def test_property_update_with_defined_nonobject_union_alternatives(tmp_path, mode, opt):
    code = r'''
class Box {public $p=4;}
function assign(object|int $o,$v) {$o->p=$v;return $o->p;}
function add(object|int $o,$v) {$o->p+=$v;return $o->p;}
function preinc(object|int $o) {return ++$o->p;}
function postinc(object|int $o) {return $o->p++;}
function predec(object|int $o) {return --$o->p;}
function postdec(object|int $o) {return $o->p--;}
$out=[];
foreach(['assign','add','preinc','postinc','predec','postdec'] as $f) {
    for($i=0;$i<60;$i++) $r=$f(new Box,3);$out[]=$r;
    try {$f(2,3);}catch(Error $e) {$out[]=$e->getMessage();}
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [3,'Attempt to assign property "p" on int',
        7,'Attempt to assign property "p" on int',
        5,'Attempt to increment/decrement property "p" on int',
        4,'Attempt to increment/decrement property "p" on int',
        3,'Attempt to increment/decrement property "p" on int',
        4,'Attempt to increment/decrement property "p" on int']
    assert p.stderr == ""
