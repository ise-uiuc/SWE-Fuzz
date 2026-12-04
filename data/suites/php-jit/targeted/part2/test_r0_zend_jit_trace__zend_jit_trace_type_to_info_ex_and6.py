"""Public CLI regressions for trace SSA guards and call-frame bookkeeping."""
import json

import pytest

import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("builder", [
    builders.test_numeric_and_array_workloads,
    builders.test_reused_numeric_results_and_zero_length_entry,
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_recursive_return_rebuilds_numeric_caller_frame,
])
def test_cli_trace_workloads(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_global_groups_and_indirect_array_guards(run_cli, tmp_path, mode, optimization):
    code = r'''
$ga=3;$gb=5;$gc=7;
function globals_group() {global $ga,$gb,$gc;return $ga+$gb+$gc;}
function aliases($a,$key) {
    $name='a';$copy=&$$name;$sum=0;
    for($i=0;$i<20;$i++) {$a[$key]+=1;$sum+=$a[$key];}
    $a[1]=$a;
    return [$sum,$copy[$key],$a[1][$key]];
}
function byref(&$x) {$x+=2;return $x;}
function dispatch($f,$a) {return [$f($a[0]),$a[0]];}
function typed(): int {return 7;}
function &typedref(&$v): int {return $v;}
$out=[];
for($i=0;$i<80;$i++)$r=globals_group();$out[]=$r;
foreach([[3,4],[0=>3,'x'=>4]] as $a) {
    for($i=0;$i<80;$i++)$r=aliases($a,0);$out[]=$r;
}
for($i=0;$i<80;$i++) {$x=3;$r=[dispatch('byref',[3]),typed(),typedref($x)];}
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [15, [270, 23, 23], [270, 23, 23], [[5, 5], 7, 3]]
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot", ["1", "0"])
def test_magic_calls_with_completed_nested_calls(run_cli, tmp_path, optimization, hot):
    code = r'''
class Magic {
    public function __call($name,$args) {return [$name,$args];}
    public static function __callStatic($name,$args) {return [$name,$args];}
}
function identity($x) {return $x;}
function invoke($o) {
    return $o->outer(str_repeat(identity('x'),2),
        $o->inner(strtoupper(identity('ab'))),strlen(identity('abc')));
}
for($i=0;$i<100;$i++)$r=invoke(new Magic);
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=" + hot,
        "opcache.jit_debug=524288",
    ])
    assert p.exit_code == 0, p.stderr[-2000:]
    assert json.loads(p.stdout) == ["outer", ["xx", ["inner", ["AB"]], 3]]
    assert "TSSA" in p.stderr


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_method_side_trace_diagnostics(run_cli, tmp_path, optimization):
    code = r'''
class Counter {
    public function work($a) {
        $sum=0;
        for($i=0;$i<100;$i++) {
            if($i<50)$sum+=$a;else $sum+=$a*2;
        }
        return $sum;
    }
}
$c=new Counter;
for($j=0;$j<30;$j++)$r=$c->work(3);
echo $r,"\n";
'''
    p = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization, "opcache.jit_debug=524288"])
    assert p.exit_code == 0, p.stderr[-2000:]
    assert p.stdout == "450\n"
    assert "TSSA start (side trace" in p.stderr
    assert "Counter::work()" in p.stderr


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot", ["1", "0"])
def test_internal_trampoline_nested_arguments(run_cli, tmp_path, optimization, hot):
    code = r'''
function user($x) {return array_sum([$x,2]);}
function invoke($o) {
    return [$o->test(array_sum([1,2]),user(3),str_repeat('x',2)),
            $o->test($o->test(array_sum([2,3])),user(4)),
            _ZendTestClass::test(array_sum([3,4]),user(5))];
}
$o=new _ZendTestClass;
for($i=0;$i<100;$i++)$r=invoke($o);
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization, "opcache.jit_hot_func=" + hot])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["test", "test", "test"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_array_layout_and_reference_operands(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public $p;}
function write($a,$v) {$a[0]=$v;return $a[0];}
function read($a) {return $a[0];}
function &byref(&$v): int {return $v;}
function scalar_constant(): string {return 9;}
function verify(&$v): int {return $v;}
function bump(&$x) {$x++;return $x;}
function call($f,$x) {return $f($x);}
function refs($a) {global $g1,$g2,$g3;return [$g1,$g2,$g3];}
function self_object($o) {$o->p=$o;return $o->p===$o;}
function compound($a) {$a[0]+=2;return $a[0];}
$out=[];
foreach([[3,4],[0=>3,'x'=>4]] as $a) {
    for($i=0;$i<80;$i++)$r=[write($a,7),read($a),compound($a)];$out[]=$r;
}
for($i=0;$i<80;$i++) {
    $n=3;$a=[&$n];$b=compound($a);
    $g1=1;$g2=2;$g3=3;
    $r=[$b,byref($n),scalar_constant(),call('bump',3),refs($a),self_object(new Box),verify($n)];
}
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[7, 3, 5], [7, 3, 5], [5, 5, "9", 4, [1, 2, 3], True, 5]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_unused_recursive_returns_and_referenced_globals(run_cli, tmp_path, mode, optimization):
    code = r'''
$a=1;$b=2;$c=3;
function recursive($n) {
    if($n) recursive($n-1);
    global $a,$b,$c;
    $a++;$b++;$c++;
    return $n;
}
function globals_inside_loop($n) {
    $s=0;
    for($i=0;$i<$n;$i++) {global $a,$b,$c;$s+=$a+$b+$c;}
    return $s;
}
for($i=0;$i<60;$i++)recursive(12);
echo json_encode([$a,$b,$c,globals_inside_loop(10)]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=3"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [781, 782, 783, 23460]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_symbol_table_guards_on_scalar_and_container_operations(run_cli, tmp_path, mode, optimization):
    code = r'''
function strings($x) {
    $name='x';$$name=$x;
    $before=$x++;$concat=$x.'!';$rope="<{$x}:{$before}>";
    $contained=in_array($x,['10','11','12'],true);
    return [$before,$x,$concat,$rope,$contained,isset($x)];
}
function integer_ops($x,$y) {
    $name='x';$$name=$x;
    return [$x.$y,in_array($x,[1,2,3],true),isset($x)];
}
function defaults($a=1,$b=2,$c=3) {$name='b';$$name++;return [$a,$b,$c];}
function returned($x): string {$name='x';$$name=$x;return $x;}
function returned_int($x): int {$name='x';$$name=$x;return $x;}
function containers($a,$k) {
    $name='a';$$name=$a;
    $a[$k]=7;$r=$a[$k];$ref=&$a[$k];$ref++;
    return [$r,isset($a[$k]),$a[$k]];
}
function globals_loop($n) {
    $name='n';$$name=$n;$s=0;
    for($i=0;$i<$n;$i++) {global $g1,$g2,$g3;$s+=$g1+$g2+$g3;}
    return $s;
}
$g1=1;$g2=2;$g3=3;
$out=[];
for($i=0;$i<80;$i++)$r=[strings('9'),integer_ops(3,4),defaults(),returned('abc'),returned_int(7)];
$out[]=$r;
foreach([[3,4],[0=>3,'x'=>4]] as $a) {
    for($i=0;$i<80;$i++)$r=containers($a,0);$out[]=$r;
}
for($i=0;$i<80;$i++)$r=globals_loop(20);$out[]=$r;
$a=[0=>3,'x'=>4];$key=0;$total=0;
for($i=0;$i<80;$i++) {$a[0]=7;$total+=$a[$key];}
$out[]=$total;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [["9", 10, "10!", "<10:9>", False, True], ["34", True, True], [1, 3, 3], "abc", 7],
        [7, True, 8], [7, True, 8], 120, 560]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_implicit_arrays_string_keys_and_value_arguments(run_cli, tmp_path, mode, optimization):
    code = r'''
function fetch($a,$key) {
    extract(['a'=>$a,'key'=>$key]);
    $ref=&$a[$key];$ref=7;
    return [$a[$key],isset($a[$key])];
}
function check($a,$key) {
    extract(['a'=>$a,'key'=>$key]);
    return isset($a[$key]);
}
function member($x) {return in_array($x,['aa','bb','cc'],true);}
function take($v) {return $v+1;}
function dispatch($f,$a) {return $f($a[0]);}
function expr(int $x,int $a,int $b) {return ($x+1)+($a<$b?2:3);}
$out=[];
foreach([null,[],['k'=>3]] as $a) {
    for($i=0;$i<80;$i++)$r=fetch($a,'k');$out[]=$r;
}
foreach([null,3,'abc',['k'=>1]] as $a) {
    for($i=0;$i<80;$i++)$r=check($a,'k');$out[]=$r;
}
for($i=0;$i<80;$i++)$r=[member(3),dispatch('take',[3]),expr(5,2,3)];$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[7, True]]*3 + [False, False, False, True, [False, 4, 8]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253"])
def test_missing_packed_array_element_compound_assignment(run_cli, tmp_path, mode):
    code = r'''
function missing($a) {$a[1]+=2;return $a;}
$warnings=0;set_error_handler(function($n,$s) use(&$warnings) {
    if($s==='Undefined array key 1') {$warnings++;return true;}
    return false;
});
for($i=0;$i<80;$i++)$r=missing([3]);
echo json_encode([$r,$warnings]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3, 2], 80]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_first_scalar_operations_and_coerced_returns(run_cli, tmp_path, mode, optimization):
    code = r'''
function plain_inc($x) {return ++$x;}
function alias_inc($x,$flag=false) {if($flag)extract([]);return ++$x;}
function to_string($x,$flag=false): string {if($flag)extract([]);return $x;}
function to_int($x,$flag=false): int {if($flag)extract([]);return $x;}
function member($x) {return in_array($x,['aa','bb','cc'],true);}
function sink($x) {return $x;}
function byval($f,$a) {return $f($a['k']);}
for($i=0;$i<80;$i++)$r=[plain_inc('9'),alias_inc('9'),to_string(7),to_string('hi'),
    to_int('7'),to_int(7),member(3),byval('sink',['k'=>3])];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [10, 10, "7", "hi", 7, 7, False, 3]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_carried_packed_and_hash_array_types(run_cli, tmp_path, mode, optimization):
    code = r'''
function compound($a,$n) {for($i=0;$i<$n;$i++)$a[0]+=1;return $a[0];}
function assign($a,$n) {for($i=0;$i<$n;$i++)$a[0]=$a[0]+1;return $a[0];}
function nested($a,$n) {for($i=0;$i<$n;$i++)$a[0][0]+=1;return $a[0][0];}
function read_modify($a,$n) {
    for($i=0;$i<$n;$i++) {$a[0]+=1;$copy=$a;$a=$copy;}
    return $a[0];
}
$out=[];
foreach([[3,4],[0=>3,'x'=>4]] as $a) {
    for($i=0;$i<40;$i++)$r=[compound($a,20),assign($a,20),nested([$a],20),read_modify($a,20)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[23]*4]*2
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_array_return_verification_and_reused_string_destinations(run_cli, tmp_path, mode, optimization):
    code = r'''
function aliased_return($x,$flag=false): array {if($flag)extract([]);return $x;}
function array_return($x): array {return $x;}
function overwrite($x,$y) {$y=$x++;return [$x,$y];}
function pre_overwrite($x,$y) {$y=++$x;return [$x,$y];}
function loop_overwrite($x,$y) {
    for($i=0;$i<20;$i++) {$y=str_repeat('a',3);$y=$x++;}
    return [$x,$y];
}
for($i=0;$i<80;$i++)$r=[aliased_return([3]),array_return([3]),
    overwrite(3,'old'),pre_overwrite(3,'old'),loop_overwrite(3,'old')];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3], [3], [4, 3], [4, 4], [23, 22]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
def test_mixed_internal_return_arrays_and_extra_arguments(run_cli, tmp_path, mode):
    code = r'''
function decoded($v): array {return json_decode($v,true);}
function decoded_alias($v): array {extract(['x'=>json_decode($v,true)]);return $x;}
function zero() {return func_num_args();}
function one($v) {return [func_num_args(),$v];}
function invoke($f,$a) {return $f($a[0],$a[1]);}
for($i=0;$i<80;$i++)$r=[decoded('[3]'),decoded_alias('[3]'),invoke('zero',[3,4]),invoke('one',[3,4])];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3], [3], 2, [2, 3]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253"])
def test_empty_or_packed_array_fetches_with_reference_writes(run_cli, tmp_path, mode):
    code = r'''
function empty_range() {
    $a=range(1,1);unset($a[0]);$r=&$a[0];$r=3;return $a;
}
function empty_values() {
    $a=array_values([]);$r=&$a[0];$r=3;return $a;
}
function empty_fill($n) {
    $a=array_fill(0,$n,3);$r=&$a[0];$r=7;return $a;
}
function twice($a) {$r=&$a[0];$r=7;$s=&$a[1];$s=9;return $a;}
for($i=0;$i<80;$i++)$r=[empty_range(),empty_values(),empty_fill(0),twice([3,4])];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3], [3], [7], [7, 9]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_array_replacement_between_layout_guards(run_cli, tmp_path, mode, optimization):
    code = r'''
function replace($a,$b,$n) {
    $sum=0;
    for($i=0;$i<$n;$i++) {$sum+=$a[0];$a=$b;$sum+=$a[0];}
    return [$sum,$a];
}
$out=[];
foreach([[[3,4],[5,6]],[[0=>3,'x'=>4],[0=>5,'x'=>6]]] as [$a,$b]) {
    for($i=0;$i<40;$i++)$r=replace($a,$b,20);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[198, [5, 6]], [198, {"0": 5, "x": 6}]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
def test_empty_variadic_argument_array_is_written_by_reference(run_cli, tmp_path, mode):
    code = r'''
function arguments() {$a=func_get_args();$r=&$a[0];$r=7;return $a;}
for($i=0;$i<80;$i++)$r=arguments();
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
def test_increment_result_after_temporary_string_values(run_cli, tmp_path, mode):
    code = r'''
function sink($x) {return strlen($x);}
function post($x) {sink(str_repeat('a',3));return $x++;}
function pre($x) {sink(str_repeat('a',3));return ++$x;}
function loop($x) {
    $sum=0;
    for($i=0;$i<20;$i++) {sink(str_repeat('a',3));$sum+=$x++;}
    return $sum;
}
for($i=0;$i<80;$i++)$r=[post(3),pre(3),loop(3)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [3, 4, 250]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_increment_temporary_slots_after_concatenation_and_interpolation(run_cli, tmp_path, mode, optimization):
    code = r'''
function emitted($x,$s) {echo $s.'!';return $x++;}
function rope($x,$s) {echo "<{$s}:{$s}>";return ++$x;}
function multiple($x,$s) {
    $out=[];
    for($j=0;$j<3;$j++) {echo $s.'!';$out[]=$x++;}
    return $out;
}
$out=[];
for($i=0;$i<40;$i++)$r=[emitted(3,'a'),rope(3,'b'),multiple(3,'c')];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "a!<b:b>c!c!c!"*40 + "[3,4,[3,4,5]]\n"
    assert p.stderr == ""
