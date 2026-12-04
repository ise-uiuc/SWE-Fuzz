import json

import pytest

from test_r1_workloads import php_script, ARITHMETIC, ARRAYS, OBJECTS


ERRORS = r'''
class Uninit { public int $p; public static int $s; }
function divide($a,$b) {return $a/$b;}
function mod($a,$b) {return $a%$b;}
function shift($a,$b) {return $a<<$b;}
function invalid_add($a,$b) {return $a+$b;}
function prop($o) {return $o->p;}
function static_prop() {return Uninit::$s;}
function bad_return($v): int {return $v;}
function required(int $v): int {return $v;}
function missing_variable($set) {if($set) $a=3; return $a+1;}
function undefined_constant() {return NEVER_DEFINED;}
function unhandled_match($v) {return match($v) {1=>2,3=>4};}
function catch_it($f,$args) {
    try {return $f(...$args);} catch(Throwable $e) {return [get_class($e),$e->getMessage()];}
}
$errors=[];
set_error_handler(function($no,$msg) use (&$errors) {$errors[]=$msg;return true;});
for($i=0;$i<80;$i++) {
    divide(9,3); mod(9,3); shift(3,2); invalid_add(2,3);
    bad_return(2); required(3); missing_variable(true); unhandled_match(1);
}
$out=[];
foreach([["divide",[2,0]],["mod",[2,0]],["shift",[2,-1]],
    ["invalid_add",[[],2]],["prop",[new Uninit]],["static_prop",[]],
    ["undefined_constant",[]],["unhandled_match",[7]]] as [$f,$args]) {
    $out[]=catch_it($f,$args);
}
$out[]=missing_variable(false);
$types=[];
foreach([["bad_return",[[]]],["required",[[]]],["required",[]]] as [$f,$args]) {
    try {$f(...$args);} catch(Throwable $e) {$types[]=get_class($e);}
}
echo json_encode([$out,$errors,$types]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1251"])
def test_exceptions_and_undefined_values_after_warmup(tmp_path,mode):
    p=php_script(tmp_path,ERRORS,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[
        ["DivisionByZeroError","Division by zero"],
        ["DivisionByZeroError","Modulo by zero"],
        ["ArithmeticError","Bit shift by negative number"],
        ["TypeError","Unsupported operand types: array + int"],
        ["Error","Typed property Uninit::$p must not be accessed before initialization"],
        ["Error","Typed static property Uninit::$s must not be accessed before initialization"],
        ["Error",'Undefined constant "NEVER_DEFINED"'],
        ["UnhandledMatchError","Unhandled match case 7"],1],
        ["Undefined variable $a"],["TypeError","TypeError","ArgumentCountError"]]
    assert p.stderr==""


MISC = r'''
namespace Work;
const LOCAL=7;
function constants($name) {return [LOCAL,\PHP_INT_SIZE,constant($name),defined("Work\\LOCAL"),defined("NO_SUCH_CONST")];}
function builtin($s,$a,$v) {
    $rope="a{$s}b{$s}c";
    return [str_contains($s,"b"),str_starts_with($s,"a"),str_ends_with($s,"c"),
        strlen($s),count($a),in_array($v,[1,2,3],true),in_array($s,["abc","def"],true),
        $rope,abs(-3),intdiv(11,3),array_key_exists("k",$a),sprintf("%s:%d",$s,3)];
}
function generator($n) {for($i=0;$i<$n;$i++) {yield $i=>$i*2;} return 9;}
function iterate($n) {$g=generator($n);$s=0;foreach($g as $k=>$v) {$s+=$k+$v;}return [$s,$g->getReturn()];}
function cast($v) {return [(int)$v,(float)$v,(string)$v,(bool)$v];}
function dynamic($v) {$name="x";$$name=$v;$y=&$$name;$y+=1;return $x;}
function finally_return($n) {try {if($n) throw new \Exception("x");return 3;} catch(\Exception $e) {return 4;} finally {$x=2;}}
function irreducible($n) {$s=0;if($n%2) goto b;a:$s++;b:$n--;if($n>0) goto a;return $s;}
function silent() {return @$not_defined;}
function resource($r) {return [is_resource($r),get_resource_type($r)];}
$out=[];$resource=fopen("php://memory","w+");
for($i=0;$i<80;$i++) {
    $a=constants("Work\\LOCAL");$b=builtin("abc",["k"=>4],2);$c=iterate(5);
    $d=cast("12");$e=dynamic(7);$f=finally_return(0);$g=finally_return(1);
    $h=irreducible(6);$j=silent();$k=resource($resource);
    $fiber=new \Fiber(function() {\Fiber::suspend(3);return 5;});
    $v=$fiber->start();$fiber->resume();$w=$fiber->getReturn();
}
fclose($resource);
echo json_encode([$a,$b,$c,$d,$e,$f,$g,$h,$j,$k,$v,$w]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1225","1235","1251"])
def test_constants_builtins_generators_fibers_and_control_flow(tmp_path,mode):
    p=php_script(tmp_path,MISC,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[7,8,7,True,False],
        [True,True,True,3,1,True,True,"aabcbabcc",3,3,True,"abc:3"],
        [30,9],[12,12,"12",True],8,3,4,6,None,[True,"stream"],3,5]
    assert p.stderr==""


@pytest.mark.parametrize("mode,code,expected", [
    ("function",ARITHMETIC,[7,8,10,9,9,8]),
    ("tracing",ARITHMETIC,[7,8,10,9,9,8]),
    ("function",ARRAYS,[3,9,3,200,200]),
    ("tracing",ARRAYS,[3,9,3,200,200]),
    ("function",OBJECTS,True),("tracing",OBJECTS,True)])
def test_jit_without_opcache_optimizer(tmp_path,mode,code,expected):
    p=php_script(tmp_path,code,mode,["opcache.optimization_level=0"])
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)[-1]==expected
    assert p.stderr==""


def test_oversized_jit_buffer_disables_jit(tmp_path):
    p=php_script(tmp_path,'echo json_encode(opcache_get_status(false)["jit"]["enabled"]),"\\n";',
        options=["opcache.jit_buffer_size=2147483649"])
    assert p.returncode==0
    assert p.stdout=="false\n"
    assert p.stderr=="Warning: JIT on x86_64 doesn't support opcache.jit_buffer_size above 2G. in Unknown on line 0\n"
