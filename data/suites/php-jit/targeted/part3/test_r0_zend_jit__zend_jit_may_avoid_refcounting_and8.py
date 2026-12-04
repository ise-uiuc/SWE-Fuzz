"""Exercise JIT decisions through ordinary PHP scripts and CLI settings."""
import json
import concurrent.futures
import http.client
import os
import signal
import socket
import subprocess
import time

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "1251", "1252", "1201", "1202", "1203", "1204", "1205"])
def test_chained_fetches_and_argument_reference_modes(run_cli, tmp_path, mode):
    code = r'''
#[AllowDynamicProperties]
class Box {public $child;public $items;public $p=7;}
function value($v) {return $v;}
function reference(&$v) {return $v;}
function work($a,$o,$f,$name) {
    return [value($a[0]->p),$f($a[0]->p),reference($a[0]->p),
        value($a[1][0]),$f($a[1][0]),reference($a[1][0]),
        $o->child->p,$o->child->{$name},$o->child->{''},$o->child->{12},
        $a[1][0],empty($a[1][0]),isset($a[1][0]),
        empty($o->items[0]),isset($o->items[0]),$o->items[0]];
}
$o=new Box;$o->child=new Box;$o->child->{''}=8;$o->child->{12}=9;$o->items=[11];
$a=[$o->child,[10]];
for($i=0;$i<80;$i++)$r=work($a,$o,'value','p');
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,7,7,10,10,10,7,7,8,9,10,False,True,False,True,11]
    assert p.stderr == ""


@pytest.mark.parametrize("expression,expected", [
    ("$a[0]->{$name}", 7),
    ("$a[0]->{''}", 8),
    ("$a[0]->{12}", 9),
    ("$a[1]->p", None),
    ("empty($a[2][0])", False),
    ("$f($a[0]->p)", 7),
    ("$f($a[2][0])", 10),
])
@pytest.mark.parametrize("callee", ["value", "reference"])
def test_individual_chained_fetch_decisions(run_cli, tmp_path, expression, expected, callee):
    code = r'''
#[AllowDynamicProperties]
class Box {public $p=7;}
function value($v) {return $v;}
function reference(&$v) {return $v;}
function work($a,$name,$f) {return EXPRESSION;}
$b=new Box;$b->{''}=8;$b->{12}=9;
set_error_handler(function($n,$m){return true;});
for($i=0;$i<80;$i++)$r=work([$b,'text',[10]],'p','CALLEE');
echo json_encode($r),"\n";
'''.replace("EXPRESSION", expression).replace("CALLEE", callee)
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1204", "1205"])
def test_calls_with_conditional_and_terminating_arguments(run_cli, tmp_path, mode):
    code = r'''
function sink($v) {return $v;}
function a($flag) {return sink($flag?3:4);}
function b($flag) {return strlen($flag?'abc':'abcd');}
function c($flag) {return sink($flag?5:exit('bye'));}
function d($flag) {return sink($flag?6:throw new Exception('bad'));}
function indirect($f,$flag) {return $f($flag?7:8);}
for($i=0;$i<50;$i++)$r=[a(true),a(false),b(true),c(true),d(true),indirect('sink',false)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [3,4,3,5,6,8]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1204", "1205", "1215", "1235", "tracing", "0053"])
def test_typed_calls_closures_and_ssa_diagnostics(run_cli, tmp_path, mode):
    code = r'''
class Item {public $v=4;}
interface Named {}
class NamedItem extends Item implements Named {}
function obj(Item $x) {return $x->v;}
function intersection(Item&Named $x) {return $x->v+1;}
function union(Item|int $x) {return is_int($x)?$x:$x->v;}
function scalar(int|string $x) {return (int)$x;}
function leaf($v) {return $v+1;}
function middle($v) {return leaf($v)+strlen((string)$v);}
function calls($o,$v) {return [obj($o),intersection($o),union($o),scalar($v),middle($v)];}
function indirect($v) {$name='v';return $$name;}
$closure=function($v) {return $v+2;};
$o=new NamedItem;
for($i=0;$i<50;$i++)$r=[calls($o,3),indirect(8),$closure(4)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.jit_debug=2", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr[-2000:]
    assert json.loads(p.stdout) == [[4,5,4,3,5],8,6]
    assert "JIT" in p.stderr


@pytest.mark.parametrize("mode", ["1203", "1204", "1205", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_phi_values_and_integer_ranges(run_cli, tmp_path, mode, optimization):
    code = r'''
function ranges(int $x) {
    $a=$x&7;$b=($x&7)+1;$c=$x&0;
    return [$a===$b,$a==$b,$a<=$b,$a<$b,$a!==$b,$a!=$b,
            $a===3,3===$a,$c===$a,$a===$c];
}
function loops(int $n,bool $flag) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        if($flag)$x=$i+2;else $x=$i+3;
        $y=$x*2;
        if($i&1) {$s+=$x;$s+=$y;} else {$s+=$y;$s+=$x;}
        $x=$x+1;$s+=$x;
    }
    return $s;
}
function array_return($flag) {
    $x=[];
    if($flag)goto label;
    goto label;
label: $x[]=7;return $x;
}
for($i=0;$i<60;$i++)$r=[ranges(3),loops(10,true),loops(10,false),array_return(true)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[False,False,True,True,True,True,True,True,False,False],270,310,[7]]
    assert p.stderr == ""


@pytest.mark.parametrize("tail", ["$s+=$x;", "unset($x);", "$x=99;", "$s+=$x;unset($x);", "$x=$x;", "$x=$x+1;"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_uses_with_reversed_source_order(run_cli, tmp_path, tail, optimization):
    code = r'''
function work($n) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        goto define;
consume:
        TAIL
        continue;
define:
        $x=$i+1;
        $y=$x*2;
        $s+=$y;
        goto consume;
    }
    return $s;
}
for($i=0;$i<60;$i++)$r=work(12);
echo $r,"\n";
'''.replace("TAIL", tail)
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == ("234\n" if "$s+=$x" in tail else "156\n")
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1204", "1205", "1215"])
def test_exception_in_argument_before_send_or_call(run_cli, tmp_path, mode):
    code = r'''
function sink($v) {return $v;}
function stop($e) {return sink(throw $e);}
try {stop(new Exception('argument stopped'));}
catch (Exception $e) {echo $e->getMessage(),"\n";}
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "argument stopped\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
@pytest.mark.parametrize("argument", ["eval('return 7;')", "include __DIR__.'/value.php'", "(yield 7)"])
def test_trace_stops_during_argument_evaluation(run_cli, tmp_path, mode, argument):
    (tmp_path / "value.php").write_text("<?php return 7;\n")
    code = r'''
function target($x) {return $x;}
function work() {return target(ARGUMENT);}
for($i=0;$i<60;$i++) {
    $r=work();
    if($r instanceof Generator) {$r->current();$r->send(7);$r=$r->getReturn();}
}
echo $r,"\n";
'''.replace("ARGUMENT", argument)
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "7\n"
    assert p.stderr == ""


@pytest.mark.parametrize("length", [4,5,6,7,8,10,12,16])
def test_trace_limit_in_pending_call(run_cli, tmp_path, length):
    code = r'''
function target($a,$b,$c,$d) {return $a+$b+$c+$d;}
function work($x) {return target($x,$x+1,$x+2,$x+3);}
for($i=0;$i<80;$i++)$r=work(3);
echo $r,"\n";
'''
    p = run_php(run_cli, tmp_path, code, "tracing", [
        "opcache.optimization_level=0", "opcache.jit_max_trace_length="+str(length)])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "18\n"
    assert p.stderr == ""


@pytest.mark.parametrize("count", [2000,8000])
def test_execution_time_limit_during_first_compilation(run_cli, tmp_path, count):
    # Set the timer only after the library has been parsed and cached.
    body = "".join(f"$v{j}=$x+{j};" for j in range(count))
    body += "return " + "+".join(f"$v{j}" for j in range(count)) + ";"
    (tmp_path / "timed.php").write_text("<?php function timed($x){"+body+"}\n")
    p = run_php(run_cli, tmp_path,
                "require __DIR__.'/timed.php';set_time_limit(1);echo timed(3);",
                "1215", ["opcache.optimization_level=0", "memory_limit=-1"])
    if p.exit_code == 255:
        assert "Maximum execution time of 1 second exceeded" in p.stderr
        assert p.stdout == ""
    else:
        assert p.exit_code == 0, p.stderr
        assert p.stdout == str(3*count+count*(count-1)//2)
        assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1204", "1205", "1215", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_fresh_local_array_cleanup_at_entry_backedge(run_cli, tmp_path, mode, optimization):
    code = r'''
function fresh($flag) {
    $a=[$flag];
    if($flag)return count($a);
    return count($a)+1;
}
function entry() {
again:
    $a=[$GLOBALS['remaining']];
    if(--$GLOBALS['remaining']>0)goto again;
    if($GLOBALS['flag'])return count($a);
    return count($a)+2;
}
for($i=0;$i<50;$i++) {
    $GLOBALS['remaining']=4;$GLOBALS['flag']=($i&1);
    $r=[fresh(true),fresh(false),entry()];
}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[1,2,1]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_last_trace_use_has_a_cold_dominated_use(run_cli, tmp_path, optimization):
    code = r'''
function work($n,$cold) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        goto define;
consume:
        $s+=$x;
        continue;
define:
        $x=$i+1;
        $y=$x*2;
        $s+=$y;
        if($cold)goto consume;
    }
    return $s;
}
for($i=0;$i<60;$i++)$r=work(12,false);
echo $r,':',work(12,true),"\n";
'''
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "156:234\n"
    assert p.stderr == ""




