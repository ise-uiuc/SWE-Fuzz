import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1105", "1202", "0054"])
def test_dynamic_many_argument_calls_references_after_quick_flag_limit(tmp_path, mode):
    sig = ",".join(f"&$a{i}" if i in [0,12,15] else f"$a{i}" for i in range(16))
    vals = ",".join(f"$o->a[{i}]" for i in range(16))
    code = f'''
class Box {{public array $a;public function __construct() {{$this->a=range(0,15);}}}}
function f({sig}) {{$a0+=1;$a12+=2;$a15+=3;return [$a0,$a12,$a15];}}
function g({sig}) {{$a0+=4;$a12+=5;$a15+=6;return [$a0,$a12,$a15];}}
function callit($fn,$o) {{return $fn({vals});}}
function named($fn,$o) {{return $fn(a15:$o->a[15],a0:$o->a[0],
    {','.join(f'a{i}:$o->a[{i}]' for i in range(1,15))});}}
$out=[];foreach(['f','g'] as $fn) {{
    for($i=0;$i<80;$i++) {{$o=new Box;$r=callit($fn,$o);}}
    $out[]=[$r,$o->a];
    for($i=0;$i<80;$i++) {{$o=new Box;$r=named($fn,$o);}}
    $out[]=[$r,$o->a];
}}
echo json_encode($out),"\\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    expected = []
    for adds in [(1,2,3),(4,5,6)]:
        a = list(range(16))
        for k,v in zip([0,12,15],adds):
            a[k] += v
        expected.extend([[[a[0],a[12],a[15]],a]]*2)
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("options", [[],["opcache.jit_max_polymorphic_calls=1"],
    ["opcache.jit_max_polymorphic_calls=8"],["opcache.jit_debug=4190214"]])
def test_method_call_switches_between_real_methods_magic_and_static_targets(tmp_path, options):
    code = r'''
class Real {public function work($a,$b) {return $a+$b;}}
class Magic {public function __call($n,$args) {return [$n,$args];}}
class StaticReal {public static function work($a,$b) {return $a*$b;}}
class StaticMagic {public static function __callStatic($n,$args) {return [$n,$args];}}
function val($x) {return $x;}
function direct($o) {return $o->work(val(3),val(4));}
function nested($o) {return $o->work(val(3)+val(1),val(4)*val(2));}
function dynamic($o,$name) {return $o->$name(val(3),val(4));}
function static_call($class) {return $class::work(val(3),val(4));}
$out=[];
foreach([new Real,new Magic,new StaticReal,new Magic,new Real] as $o) {
    for($i=0;$i<100;$i++) $r=[direct($o),nested($o),dynamic($o,'work')];$out[]=$r;
}
foreach([StaticReal::class,StaticMagic::class] as $c) {
    for($i=0;$i<100;$i++) $r=static_call($c);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, options=options)
    assert p.returncode == 0, p.stderr[-1000:]
    magic = [["work",[3,4]],["work",[4,8]],["work",[3,4]]]
    assert json.loads(p.stdout) == [[7,12,7],magic,[12,32,12],magic,[7,12,7],
                                  12,["work",[3,4]]]
    if "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "0054"])
def test_dynamic_function_call_changes_between_internal_and_user_functions(tmp_path, mode):
    code = r'''
function user($x) {return $x.'!';}
function callit($f,$x) {return $f($x);}
function unused($f,$x) {$f($x);return 3;}
$out=[];
foreach(['strtoupper','user','strtolower','trim','user'] as $f) {
    for($i=0;$i<100;$i++) $r=[callit($f,' aB '),unused($f,' aB ')];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[" AB ",3],[" aB !",3],[" ab ",3],
                                  ["aB",3],[" aB !",3]]
    assert p.stderr == ""
