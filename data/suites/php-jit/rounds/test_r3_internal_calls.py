import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "1202"])
@pytest.mark.parametrize("limit", [1, 8])
def test_internal_trampolines_nested_calls_and_polymorphic_exits(tmp_path, mode, limit):
    code = r'''
class UserMagic {function __call($name,$args) {return [$name,$args];}}
function value($x) {return $x;}
function forward_target() {return 37;}
function direct($o) {return $o->test(1,2,3);}
function nested($o) {return $o->TeSt(value(1),strlen(value('abc')),value(4));}
function dynamic($o,$name) {return $o->$name(value(6),intval('7'));}
function static_call($c) {return $c::TeSt(value(1),strlen(value('x')));}
function forward($o) {return $o->forward_target();}
$out=[];
foreach([new _ZendTestClass,new UserMagic,new _ZendTestChildClass,new _ZendTestClass] as $o) {
    for($i=0;$i<100;$i++) $r=[direct($o),nested($o),dynamic($o,'test')];
    $out[]=$r;
}
foreach([_ZendTestClass::class] as $c) {
    for($i=0;$i<100;$i++) $r=static_call($c);$out[]=$r;
}
foreach([new _ZendTestMagicCall,new _ZendTestMagicCallForward] as $o) {
    for($i=0;$i<100;$i++) $r=forward($o);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode,
                   [f"opcache.jit_max_polymorphic_calls={limit}"])
    assert p.returncode == 0, p.stderr
    regular = ["test", "TeSt", "test"]
    magic = [["test", [1, 2, 3]],
             ["TeSt", [1, 3, 4]], ["test", [6, 7]]]
    assert json.loads(p.stdout) == [regular, magic, regular, regular,
                                  "TeSt", ["forward_target", []], 37]
    assert p.stderr == ""


def test_internal_trampoline_called_in_hot_loop(tmp_path):
    p = php_script(tmp_path, r'''
$o=new _ZendTestClass;
for($i=0;$i<100;$i++) {$r=$o->test($i);}
echo $r,"\n";
''')
    assert p.returncode == 0, p.stderr
    assert p.stdout == "test\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "0054"])
def test_internal_never_cached_method_and_static_return_type(tmp_path, mode):
    code = r'''
function callit($o,$a,$s) {return $o->testTmpMethodWithArgInfo($a,$s);}
function construct($o) {return $o->returnsStatic();}
function variadic($c,$it) {return $c::variadicTest('a',$it,'b');}
$out=[];
foreach([new _ZendTestClass,new _ZendTestChildClass] as $o) {
    for($i=0;$i<100;$i++) {
        $r=callit($o,new stdClass,'xyz');
        $s=construct($o);$v=variadic(get_class($o),new ArrayIterator([1]));
    }
    $out[]=[$r,get_class($s),get_class($v),$s->intProp];
    $out[]=callit($o,null,'x');
    try {callit($o,3,'x');} catch(TypeError $e) {$out[]=$e->getMessage();}
    try {$o->returnsThrowable();} catch(Error $e) {$out[]=$e->getMessage();}
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    expected = []
    for c in ["_ZendTestClass", "_ZendTestChildClass"]:
        expected += [[None, c, c, 123], None,
                     f"{c}::testTmpMethodWithArgInfo(): Argument #1 ($tmpMethodParamName) must be of type ?object, int given",
                     "Dummy"]
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
