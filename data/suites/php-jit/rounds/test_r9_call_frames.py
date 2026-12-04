import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0051", "0151", "0053", "1202"])
@pytest.mark.parametrize("debug", ["0", "0x1C0000"])
def test_arguments_to_classes_without_constructors_use_dummy_call_frames(tmp_path, mode, debug):
    code = r'''
class EmptyBox {public $p=7;}
function val($x) {$GLOBALS['evaluated']++;return $x;}
function direct() {return (new EmptyBox(val(1),val(2)))->p;}
function dynamic($c) {return (new $c(val(3),val(4),val(5)))->p;}
function unpacked($c) {return (new $c(...[val(6),val(7)]))->p;}
function named($c) {try {return (new $c(ignored:val(8),other:val(9)))->p;} catch(Error $e) {return $e->getMessage();}}
$evaluated=0;
for($i=0;$i<80;$i++) {
    $r=[direct(),dynamic(EmptyBox::class),unpacked(EmptyBox::class),named(EmptyBox::class)];
}
echo json_encode([$r,$evaluated]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0", "opcache.jit_debug=" + debug])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[7, 7, 7, "Unknown named parameter $ignored"], 640]
    if debug == "0":
        assert p.stderr == ""
    elif mode in ["tracing", "1251", "1252", "0051", "0151"]:
        assert "TRACE" in p.stderr
        assert ">skip" in p.stderr


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0053", "1202"])
@pytest.mark.parametrize("poly", ["0", "1", "2", "8"])
def test_method_trace_exits_change_between_regular_and_magic_targets(tmp_path, mode, poly):
    code = r'''
class Regular {public function target($x,$y) {return [$x+$y,func_num_args()];}}
class Magic {public function __call($name,$args) {return [$name,$args];}}
function callit($o,$x) {return $o->target($x,$x+1);}
function nested($o,$x) {return $o->target(callit(new Regular,$x)[0],$x);}
function reference(&$o,$x) {return $o->target($x,$x+1);}
$out=[];
foreach([new Regular,new Magic,new Regular,new Magic] as $o) {
    for($i=0;$i<80;$i++) $r=[callit($o,3),nested($o,3),reference($o,3)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.jit_max_polymorphic_calls=" + poly])
    assert p.returncode == 0, p.stderr
    regular = [[7, 2], [10, 2], [7, 2]]
    magic = [["target", [3, 4]], ["target", [7, 3]], ["target", [3, 4]]]
    assert json.loads(p.stdout) == [regular, magic, regular, magic]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1251", "0051", "0151", "1202", "1215", "1105"])
def test_trait_clone_calls_with_dynamic_arity_and_extra_named_arguments(tmp_path, mode):
    code = r'''
trait Calls {
    public function run($f,$a) {return $f(...$a);}
    public function own($a) {return self::target(...$a);}
}
class A {use Calls;public static function target($x=2,...$rest) {return [$x,$rest];}}
class B {use Calls;public static function target($x=2,...$rest) {return [$x*3,$rest];}}
function target(int $x=2,...$rest) {return [$x,$rest];}
function direct($a) {return target(...$a);}
function named($f,$x) {return $f(extra:5,x:$x,other:7);}
$out=[];
foreach([[],[3],[3,4,5],['extra'=>5,'x'=>3,'other'=>7]] as $a) {
    for($i=0;$i<80;$i++) $r=[direct($a),(new A)->run('target',$a),
        (new B)->run('target',$a),(new A)->own($a),(new B)->own($a)];
    $out[]=$r;
}
for($i=0;$i<80;$i++) $r=named('target',3);$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0x7FFEBFFF", "opcache.jit_hot_func=1", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.returncode == 0, p.stderr
    expected = []
    for x, rest in [(2, []), (3, []), (3, [4, 5]), (3, {"extra": 5, "other": 7})]:
        expected.append([[x, rest]] * 4 + [[x * 3, rest]])
    expected.append([3, {"extra": 5, "other": 7}])
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
