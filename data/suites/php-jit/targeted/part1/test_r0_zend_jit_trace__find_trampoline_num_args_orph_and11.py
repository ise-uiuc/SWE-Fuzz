"""Public CLI regressions for tracing-JIT call and loop bookkeeping."""
import json

import pytest

import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("trigger", ["function", "loop", "return"])
def test_nested_internal_trampoline_arguments(run_cli, tmp_path, mode, trigger):
    builders.test_internal_trampolines_across_inlined_arguments(
        run_cli, tmp_path, mode, trigger)


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_uninitialized_slots_at_linked_loop_entries(run_cli, tmp_path, optimization):
    builders.test_unassigned_locals_at_trace_links(run_cli, tmp_path, optimization)


@pytest.mark.parametrize("limit", [5, 8, 12, 20, 40, 100])
def test_side_trace_constants_with_exit_limits(run_cli, tmp_path, limit):
    builders.test_side_trace_exit_counter_budget(run_cli, tmp_path, limit, True)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dynamic_value_and_optional_reference_sends(run_cli, tmp_path, mode, optimization):
    code = r'''
function value($x) {return $x;}
function send($f,$x,$y) {return [$f($x+$y),$f($x<$y),$f($x.$y)];}
function unused($n) {
    $x=0;
    for($i=0;$i<$n;$i++) {$x=$x+1;}
    return $i;
}
function entry() {
again:
    if(--$GLOBALS['left']>0)goto again;
    return $GLOBALS['left'];
}
$out=[];
foreach(['value','strlen'] as $f) {
    for($i=0;$i<80;$i++)$r=send($f,3,2);
    $out[]=$r;
}
for($i=0;$i<80;$i++) {
    $GLOBALS['left']=5;
    $r=[unused(20),entry()];
}
$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[5, False, "32"], [1, 0, 2], [20, 0]]
    assert result.stderr == ""


def test_large_local_variable_table_in_short_loop(run_cli, tmp_path):
    # Two bitsets for more than 131072 slots exceed the 32 KiB alloca limit.
    declarations = "".join(f"$v{i}=0;" for i in range(131080))
    code = ("function large($cold) {if($cold){" + declarations + "}"
            "$sum=0;for($i=0;$i<20;$i++)$sum+=$i;return $sum;}"
            "echo large(false),\"\\n\";")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "memory_limit=768M",
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "190\n"
    assert result.stderr == ""


@pytest.mark.parametrize("buffer", ["512", "1K", "2K", "3K", "4K", "6K", "8K", "12K", "16K", "24K", "32K", "64K"])
def test_trampoline_compilation_with_limited_code_space(run_cli, tmp_path, buffer):
    builders.test_native_trampoline_exit_pressure(run_cli, tmp_path, buffer, 60)




@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_foreach_definitions_and_phi_only_uses(run_cli, tmp_path, optimization):
    code = r'''
function work($a) {
    $last=0;
    foreach($a as $v) {$v++;$last=$v;}
    return $last;
}
function refwork(&$a) {
    foreach($a as &$v) {$v++;}
    return $v;
}
function overwritten($n) {
    $x=1;$y=2;
    for($i=0;$i<$n;$i++) {[$x,$y]=[$y,$x];}
    return [$x,$y];
}
for($j=0;$j<80;$j++) {
    $a=range(1,20);
    $r=[work($a),refwork($a),overwritten(20)];
}
echo json_encode([$r,$a]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[21, 21, [1, 2]], list(range(2, 22))]
    assert result.stderr == ""
