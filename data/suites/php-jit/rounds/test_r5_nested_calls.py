import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("1105", []), ("1005", []),
    ("tracing", ["opcache.jit_max_polymorphic_calls=1"]),
    ("tracing", ["opcache.jit_max_polymorphic_calls=10", "opcache.jit_debug=4190214"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1"]),
])
def test_nested_magic_trampolines_with_internal_and_user_calls_in_arguments(tmp_path, mode, options):
    code = r'''
class Magic {
    public function __call($name,$args) {return [$name,$args];}
    public static function __callStatic($name,$args) {return [$name,$args];}
}
class Real {
    public function inner($x) {return ['inner',[$x]];}
    public function outer($a,$b,$c) {return ['outer',[$a,$b,$c]];}
    public static function sin($x) {return ['sin',[$x]];}
    public static function sout($a,$b,$c) {return ['sout',[$a,$b,$c]];}
}
function identity($x) {return $x;}
function invoke($o,$class) {
    return [$o->outer(identity('x'),strlen(identity('abc')),$o->inner(identity(7))),
        $class::sout(identity('y'),count(identity([1,2])),$class::sin(identity(8)))];
}
$out=[];
foreach([Magic::class,Real::class,Magic::class] as $class) {
    $o=new $class;
    for($i=0;$i<80;$i++) $r=invoke($o,$class);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == [[['outer',['x',3,['inner',[7]]]],
                                   ['sout',['y',2,['sin',[8]]]]]]*3
    if "opcache.jit_debug=4190214" in options:
        assert "INIT_METHOD_CALL" in p.stderr
    else:
        assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("1253", []), ("0053", []),
    ("function", ["zend_test.observer.enabled=1", "zend_test.observer.observe_all=1",
                  "zend_test.observer.show_output=0"]),
    ("tracing", ["zend_test.observer.enabled=1", "zend_test.observer.observe_all=1",
                 "zend_test.observer.show_output=0", "zend_test.observer.set_vm_interrupt_on_begin=1"]),
])
def test_observed_frameless_temporaries_and_class_argument_and_return_guards(tmp_path, mode, options):
    code = r'''
interface I {}
class Base implements I {public $p=3;}
class Child extends Base {public $p=4;}
function make(): Base {return new Child;}
function through(I $o): I {return $o;}
function narrow(Base $o) {
    if($o instanceof Child) return through($o)->p;
    return 0;
}
function text($v) {return str_repeat($v,2);}
function work($v) {
    $a=substr(text($v),1,3);$b=str_replace(text('a'),text('b'),text($v));
    $c=strpos(text($v),text('a'));$d=trim(text($v),'a');
    return [$a,$b,$c,$d,narrow(make())];
}
for($i=0;$i<80;$i++) $r=work('abc');
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ['bca','abcabc',False,'bcabc',4]
    assert p.stderr == ""
