"""Public CLI coverage for trace compilation of calls and stack values."""
import json
import getpass

import pytest

import test_r0 as builders
from test_r10_property_guards import run_php as _run_php


def run_php(run_cli, tmp_path, code, mode="tracing", options=()):
    return _run_php(run_cli, tmp_path, code, mode,
                    ["opcache.jit_hot_func=2", *options])


def _function_entries(run_cli):
    def invoke(*args, **kwargs):
        args = tuple("opcache.jit_hot_func=2" if a == "opcache.jit_hot_func=1" else a for a in args)
        return run_cli(*args, **kwargs)
    return invoke


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("entries", [False, True])
@pytest.mark.parametrize("builder", [
    builders.test_lengths_counts_echo_and_foreach_release,
    builders.test_foreach_fallback_and_polymorphic_side_traces,
    builders.test_arguments_defaults_and_return_values,
    builders.test_this_aliases_and_bound_closure_property_scope,
    builders.test_nested_static_and_closure_arguments,
    builders.test_inherited_final_methods_from_runtime_parent,
    builders.test_frameless_argument_lifetimes,
    builders.test_reference_reads_and_assignment_results,
    builders.test_assignment_replaces_refcounted_local_and_keeps_result,
    builders.test_copies_followed_by_refcount_only_uses,
    builders.test_reused_numeric_results_and_zero_length_entry,
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_numeric_and_array_workloads,
])
def test_cli_trace_workloads(run_cli, tmp_path, mode, opt, builder, entries):
    builder(_function_entries(run_cli) if entries else run_cli, tmp_path, mode, opt)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_aliased_counts_returns_receivers_and_strings(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {
    public $v=7;
    public function value() {return $this->v;}
    public function alias() {$a=$this;return $a->value();}
}
function count_local($a) {return count($a);}
function count_ref(&$a) {return count($a);}
function count_alias($a) {extract([]);return count($a);}
function result($x): int|string {extract([]);return $x;}
function rope($a,$b) {extract([]);return "prefix:$a/$b:$a!";}
function call_ref(&$o) {return $o->value();}
function call_temp($o) {return (clone $o)->value();}
function iterate($a) {extract([]);$s=0;foreach($a as $k=>$v)$s+=$v;return $s;}
function closure_call($f) {extract([]);return $f(4);}
$out=[];
foreach([[1,2,3],[],['x'=>4,'y'=>6]] as $a) {
    for($i=0;$i<60;$i++) {
        $o=new Box;$ref=&$o;$f=fn($x)=>$x+2;
        $r=[count_local($a),count_ref($a),count_alias($a),result('ok'),
            rope('red','blue'),call_ref($ref),call_temp($o),$o->alias(),
            iterate($a),closure_call($f)];
    }
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [n,n,n,"ok","prefix:red/blue:red!",7,7,7,total,6]
        for n,total in [(3,6),(0,0),(2,10)]
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("options", [[], ["opcache.optimization_level=0"],
    ["opcache.jit_hot_func=0"], ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"]])
def test_dead_sources_and_foreach_stack_values(run_cli, tmp_path, mode, options):
    builders.test_dead_copy_sources_and_foreach_definitions(run_cli, tmp_path, mode, options)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_rope_and_internal_argument_values(run_cli, tmp_path, mode):
    builders.test_rope_and_string_membership(run_cli, tmp_path, mode)
    builders.test_frameless_second_temporary_without_refcount(run_cli, tmp_path, mode)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_enum_constant_method_receivers(run_cli, tmp_path, mode, opt):
    code = r'''
enum Item:int {
    case FIRST=7;
    public function value() {return $this->value;}
    public function self_call() {return $this->value();}
}
const FIRST=Item::FIRST;
function direct() {return Item::FIRST->value();}
function constant_receiver() {return FIRST->value();}
function nested() {return FIRST->self_call();}
for($i=0;$i<100;$i++)$r=[direct(),constant_receiver(),nested()];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt,
        "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,7,7]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_aliased_assignment_and_constant_ternary_results(run_cli, tmp_path, mode, opt):
    code = r'''
function work($flag,$x) {
    extract([]);
    $a=$flag ? 7 : 'seven';
    $b=($x=$a);
    $c=$flag ? $x : 'other';
    return [$a,$b,$c,$x];
}
function refwork(&$x,$y) {$a=($x=$y);return [$a,$x];}
function selfassign($x) {extract([]);$x=$x;return $x;}
function refs($flag) {$x=3;$r=&$x;if($flag)$x=4;return [($x=7),$x];}
$out=[];
foreach([true,false,true] as $flag) {
    for($i=0;$i<80;$i++) {$n=0;$r=[work($flag,2),refwork($n,'ok'),selfassign(3),refs($flag)];}
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[7,7,7,7],["ok","ok"],3,[7,7]],
        [["seven","seven","other","seven"],["ok","ok"],3,[7,7]],
        [[7,7,7,7],["ok","ok"],3,[7,7]],
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_live_temporary_types_across_calls_and_property_stores(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $n=3;public $m=4;function value(){return $this->n;}}
function leaf($x){return $x+2;}
function work(int $x,Box $o) {
    return [($x+1)+leaf($x),($x+2)+$o->value(),
        ($x+3)+($o->n=$x),($x+4)+($o->n+=$x),
        ($x+5)+($o->n=$o->m=$x),($x+6)+substr('1234',0,1)];
}
for($i=0;$i<80;$i++)$r=work(3,new Box);
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [9,8,9,13,11,10]
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", range(507, 514))
@pytest.mark.parametrize("kind", ["closure", "known_closure", "static", "trait", "external_static"])
def test_calls_when_trace_exit_slots_are_full(run_cli, tmp_path, fanout, kind):
    builders.test_call_lowering_at_trace_exit_limit(run_cli, tmp_path, fanout, kind)


@pytest.mark.parametrize("fanout", range(507, 514))
@pytest.mark.parametrize("tail", ["this", "verify", "rope", "foreach"])
def test_trace_exit_limit_before_value_guards(run_cli, tmp_path, fanout, tail):
    switch = "switch($key){" + "".join(
        f"case {j}:$label={j};break;" for j in range(fanout)) + "default:$label=-1;}"
    if tail == "this":
        body = "$o=$this;return $o->n+$label;"
        definition = "$raw=function(int $key,$n){"+switch+body+"};$obj=(object)['n'=>7];$f=Closure::bind($raw,$obj,null);"
        call, expected = "$f(0,3)", 7
    else:
        body, return_type, expected = {
            "verify": ("return $n;", ":int", 3),
            "rope": ('return "prefix:$n/$label!";', "", "prefix:red/0!"),
            "foreach": ("$s=0;foreach($n as $v)$s+=$v;return $s;", "", 6),
        }[tail]
        definition = f"function work(int $key,$n){return_type}{{{switch}{body}}}"
        call = {"foreach": "work(0,[1,2,3])", "rope": "work(0,'red')"}.get(tail, "work(0,3)")
    code = definition+f"for($i=0;$i<12;$i++)$r={call};echo json_encode($r);"
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.optimization_level=0",
        "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("builder", [
    builders.test_computed_numeric_copy_source_dies_after_assignment,
    builders.test_assignment_results_and_argument_lifetimes,
    builders.test_array_and_object_writes_with_live_results,
    builders.test_symbol_table_guards_and_dynamic_sends,
    builders.test_numeric_loop_copies_ternaries_and_send_variables,
])
def test_copies_and_call_operands(run_cli, tmp_path, mode, opt, builder):
    builder(run_cli, tmp_path, mode, opt)


@pytest.mark.parametrize("count", [1,2,4,8])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("operation", ["branch", "array", "method"])
def test_numeric_temporaries_survive_later_operands(run_cli, tmp_path, count, floating, operation):
    builders.test_live_expression_temporaries_at_guards(run_cli, tmp_path, count, floating, operation)


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_last_numeric_use_in_casts_sends_and_coalescing(run_cli, tmp_path, mode, opt):
    code = r'''
function take($x) {return $x;}
function byref(&$x) {return $x;}
function work(int $seed,$f) {
    $x=$seed+1;$y=$seed+2;
    $z=$x+$y;$z=$z+1;
    return $f($z);
}
function casts(int $seed) {$x=$seed+1;$y=$x*2;return (string)$x;}
function qm(int $seed,bool $b) {$x=$seed+1;$y=$x*2;return $b ? $x : $y;}
function coalesce(int $seed) {$x=$seed+1;$y=$x*2;return $x??$y;}
function short(int $seed) {$x=$seed+1;$y=$x*2;return $x?:$y;}
function send(int $seed) {$x=$seed+1;$y=$x*2;return take($x);}
function dynsend(int $seed,$f) {$x=$seed+1;$y=$x*2;return $f($x);}
$out=[];
foreach(['take','byref',fn($n)=>$n] as $f) {
    for($i=0;$i<100;$i++)$r=[work(3,$f),casts(3),qm(3,true),qm(3,false),coalesce(3),short(3),send(3),dynsend(3,$f)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt,
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[10,"4",4,8,4,4,4,4]]*3
    assert p.stderr == ""


@pytest.mark.parametrize("limit", [4,5,6,7,8,9,10,11,12,13,14,15,16,20,24,32,64])
@pytest.mark.parametrize("trigger", ["function", "loop", "return"])
def test_foreach_at_trace_recording_boundaries(run_cli, tmp_path, limit, trigger):
    code = r'''
function empty_loop($a) {foreach($a as $v){}return 7;}
function walk($a) {$s=0;foreach($a as $v){$s+=$v;}return $s;}
function keys($a) {$s=0;foreach($a as $k=>$v){$s+=$k;}return $s;}
function nested($a) {$s=0;foreach($a as $v)foreach($a as $w)$s+=$v*$w;return $s;}
function repeat($a) {$s=0;for($j=0;$j<8;$j++)foreach($a as $v)$s+=$v;return $s;}
for($i=0;$i<80;$i++)$r=[empty_loop([1,2,3]),walk([1,2,3]),keys([1,2,3]),nested([1,2,3]),repeat([1,2,3])];
echo json_encode($r),"\n";
'''
    options = ["opcache.optimization_level=0", "opcache.jit_max_trace_length="+str(limit),
        "opcache.jit_hot_func="+str(int(trigger=="function")),
        "opcache.jit_hot_loop="+str(int(trigger=="loop")),
        "opcache.jit_hot_return="+str(int(trigger=="return"))]
    p = run_php(run_cli, tmp_path, code, "tracing", options)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,6,3,36,48]
    assert p.stderr == ""


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot", ["function", "loop"])
def test_temporary_reference_method_receivers_and_unpacked_calls(run_cli, tmp_path, opt, hot):
    code = r'''
class Box {function value($x=0){return $x+7;}}
function &ref_object(&$o){return $o;}
function refcall(&$o){return ref_object($o)->value();}
function arrayref(&$a){return $a[0]->value();}
function take($x,$y=2){return $x+$y;}
function spread($f,$a){return $f(...$a);}
function arrcall($f,$a){return call_user_func_array($f,$a);}
function local_closure($x){$f=fn($n)=>$n+2;return $f($x);}
for($i=0;$i<100;$i++) {
    $o=new Box;$a=[&$o];$f=fn($n)=>$n+2;
    $r=[refcall($o),arrayref($a),spread('take',[3,4]),arrcall('take',[3,4]),local_closure(3)];
}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.optimization_level="+opt,
        "opcache.jit_hot_func="+str(int(hot=="function")),
        "opcache.jit_hot_loop="+str(int(hot=="loop")), "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,7,7,7,5]
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", range(508, 513))
@pytest.mark.parametrize("tail", ["closure", "typed_closure", "aliased_closure", "aliased_this", "reference_this"])
def test_typed_dispatch_then_guarded_call(run_cli, tmp_path, fanout, tail):
    switch = "switch($key){"+"".join(f"case {j}:$label={j};break;" for j in range(fanout))+"default:$label=-1;}"
    if tail.endswith("this"):
        prefix = "extract([]);" if tail=="aliased_this" else "$a=&$this->p;"
        code = "$raw=function(int $key){"+prefix+switch+"$self=$this;return $self->p+$label;};"
        code += "$f=Closure::bind($raw,(object)['p'=>7],null);for($i=0;$i<16;$i++)$r=$f(0);"
        expected = 7
    else:
        hint = "Closure " if tail=="typed_closure" else ""
        prefix = "extract([]);" if tail=="aliased_closure" else ""
        code = f"function work(int $key,{hint}$f){{{prefix}{switch}return $f($label);}}"
        code += "$f=fn($n)=>$n+7;for($i=0;$i<16;$i++)$r=work(0,$f);"
        expected = 7
    p = run_php(run_cli, tmp_path, code+"echo json_encode($r);", "tracing", [
        "opcache.optimization_level=0", "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_refined_numeric_sources_remain_live_after_cast_and_send(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x){return $x;}
function casts(int $x) {$v=$x+2;$r=(float)$v;return [$r,$v,$v+$r];}
function stringcast(int $x) {$v=$x+2;$r=(string)$v;return [$r,$v,$v+$v];}
function boolean(int $x) {$v=$x+2;$r=(bool)$v;return [$r,$v,$v+$v];}
function send(int $x) {$v=$x+2;$r=identity($v);return [$r,$v,$v+$v];}
function ternary(int $x,$b) {$v=$x+2;$r=$b ? $v : 9;return [$r,$v,$v+$v];}
function short(int $x) {$v=$x+2;$r=$v ?: 9;return [$r,$v,$v+$v];}
function coalesce(int $x) {$v=$x+2;$r=$v ?? 9;return [$r,$v,$v+$v];}
for($i=0;$i<100;$i++)$r=[casts(3),stringcast(3),boolean(3),send(3),ternary(3,true),short(3),coalesce(3)];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt,
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[5,5,10],["5",5,10],[True,5,10]]+[[5,5,10]]*4
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
def test_invalid_returns_and_unused_this_have_defined_errors(run_cli, tmp_path, mode):
    code = r'''
class B {function unused(){$this;return 7;}}
function missing($b):int {if($b)return 3;}
function never_return($b):never {if($b)throw new RuntimeException('expected');}
$out=[];
for($i=0;$i<80;$i++) {
    $r=(new B)->unused();
    try{missing(false);}catch(TypeError $e){$a=$e->getMessage();}
    try{never_return(false);}catch(TypeError $e){$b=$e->getMessage();}
}
echo json_encode([$r,$a,$b]);
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,"missing(): Return value must be of type int, none returned",
        "never_return(): never-returning function must not implicitly return"]
    assert p.stderr == ""


@pytest.mark.parametrize("initialize", [False, True])
@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_preloaded_enum_receivers(run_cli, tmp_path, initialize, mode):
    preload = tmp_path / "preload.php"
    preload.write_text("<?php enum Item:int {case FIRST=7;function value(){return $this->value;}}"+
        ("Item::FIRST;" if initialize else ""))
    code = r'''
function direct(){return Item::FIRST->value();}
for($i=0;$i<100;$i++)$r=direct();
echo $r;
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.preload="+str(preload),
        "opcache.preload_user="+getpass.getuser(),
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "7"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_assignment_temporaries_with_nested_op_data_and_back_edges(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=0;public static $s=0;}
function a(int $x) {$a=[];return ($a[0]=$x)+($a[1]=$x+1);}
function b(int $x) {$a=[];return ($a[0]=$x)+(($a[1]=$x+1)+($a[2]=$x+2));}
function c(int $x,Box $o) {return ($o->p=$x)+($o->p=$x+1);}
function d(int $x) {return (Box::$s=$x)+(Box::$s=$x+1);}
function e(int $x) {$a=[1,2];return ($x+1)+($a[0]=$x);}
function f(int $x) {$a=[1,2];return ($x+1)+(($a[0]=$x)+($a[1]=$x+1));}
function g(int $x) {$a=[];return ($a[0]=$x)+(($x+2)*($x+3));}
function h(int $x) {$a=[];return ($a[0]=$x)+(($x+2)+($a[1]=$x+1));}
function k(int $x) {$a=[];return ($x+1)+($a[0]=($a[1]=$x));}
function loop(int $n) {$a=[];$s=0;for($i=0;$i<$n;$i++)$s+=($i+1)+($a[0]=$i);return $s;}
for($j=0;$j<100;$j++)$r=[a(3),b(3),c(3,new Box),d(3),e(3),f(3),g(3),h(3),k(3),loop(20)];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,12,7,7,7,11,33,12,7,400]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot", [1,2,8])
def test_foreach_links_to_an_already_hot_body(run_cli, tmp_path, mode, opt, hot):
    code = r'''
function walk($a) {
    $s=0;
    foreach($a as $v) {
        $n=0;
again:  $s+=$v;$n++;
        if($n<12)goto again;
    }
    return $s;
}
function direct($a) {
    $s=0;$n=0;
    foreach($a as $v) {
again:  $s+=$v;$n++;
        if($n<12)goto again;
    }
    return $s;
}
for($i=0;$i<100;$i++)$r=[walk([1,2,3]),direct([1,2,3]),walk([]),direct([])];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+opt,
        "opcache.jit_hot_loop=1", "opcache.jit_hot_func="+str(hot), "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [72,17,0,0]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_internal_enum_constant_method_receivers(run_cli, tmp_path, mode):
    code = r'''
function check(){return Io\Poll\Backend::Poll->isAvailable();}
for($i=0;$i<100;$i++)$r=check();
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "true"
    assert p.stderr == ""
