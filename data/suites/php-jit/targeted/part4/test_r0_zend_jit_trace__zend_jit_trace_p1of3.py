"""Public CLI workloads for trace entry guards and scalar opcode lowering."""

import json

import pytest

import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("builder", [
    builders.test_reused_numeric_results_and_zero_length_entry,
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_numeric_and_array_workloads,
    builders.test_recursive_return_rebuilds_numeric_caller_frame,
])
def test_arithmetic_and_recursive_entries(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_packed_and_hash_array_loop_guards(run_cli, tmp_path, mode, optimization):
    code = r'''
function loop($a,$n) {
    $s=0;
    for($i=0;$i<$n;$i++) {$s+=$a[0];$a[0]=$a[0]+1;}
    return [$s,$a];
}
function rec($n,$a) {
    if(!$n)return $a;
    $b=rec($n-1,$a);return $b+[2=>7];
}
$out=[];
foreach([[1,2], [0=>1,'x'=>2], [1,2]] as $a) {
    for($i=0;$i<80;$i++)$r=[loop($a,20),rec(8,$a)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=3",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[210, [21, 2]], [1, 2, 7]],
        [[210, {"0": 21, "x": 2}], {"0": 1, "x": 2, "2": 7}],
        [[210, [21, 2]], [1, 2, 7]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("prefix", [0, 1, 2])
@pytest.mark.parametrize("count", [255, 256, 257])
def test_packed_entry_guard_at_exit_limit(run_cli, tmp_path, prefix, count):
    params = [f"$x{i}" for i in range(prefix)] + [f"$a{i}" for i in range(count)]
    body = "".join(f"$s+=$x{i};" for i in range(prefix))
    body += "".join(f"$s+=$a{i}[0];" for i in range(count))
    args = ["1"] * prefix + ["[1,2]"] * count
    code = ("function work(" + ",".join(params) + ") {$s=0;for($j=0;$j<4;$j++){"
            + body + "}return $s;}for($k=0;$k<10;$k++)$r=work("
            + ",".join(args) + ");echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == 4 * (count + prefix)
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_referenced_aliases_and_returned_reference_operands(run_cli, tmp_path, mode, optimization):
    code = r'''
function &ref(&$x) {return $x;}
function header_left($http_response_header,$y) {
    $alias=&$http_response_header;
    return $http_response_header+$y;
}
function header_right($x,$http_response_header) {
    $alias=&$http_response_header;
    return $x+$http_response_header;
}
function symbol_left($x,$y) {
    extract(['unused'=>1]);$alias=&$x;return $x+$y;
}
function symbol_right($x,$y) {
    extract(['unused'=>1]);$alias=&$y;return $x+$y;
}
function reference_results($x,$y) {
    $a=ref($x)+$y;$b=$x+ref($y);return [$a,$b];
}
function array_reference(array $a,&$b) {return $a+$b;}
function both_array_references(&$a,&$b) {return $a+$b;}
$out=[];
foreach([3,3.5,'3'] as $x) {
    for($i=0;$i<80;$i++)$r=[header_left($x,2),header_right(2,$x),
        symbol_left($x,2),symbol_right(2,$x),reference_results($x,2)];
    $out[]=$r;
}
$a=[1,2];$b=[0=>9,2=>7];
for($i=0;$i<80;$i++)$r=[array_reference($a,$b),both_array_references($a,$b)];
$out[]=$r;echo json_encode($out);
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [5, 5, 5, 5, [5, 5]], [5.5, 5.5, 5.5, 5.5, [5.5, 5.5]],
        [5, 5, 5, 5, [5, 5]], [[1, 2, 7], [1, 2, 7]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("builder", [
    builders.test_increment_results_and_loop_phis,
    builders.test_guarded_increment_and_overflow_results,
    builders.test_loop_phis_with_mixed_entry_and_exit_values,
    builders.test_callee_side_exit_returns_to_loop_with_aliased_locals,
])
def test_phi_and_alias_transitions(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("trigger", ["func", "loop", "return"])
def test_unknown_and_aliased_numeric_operands(run_cli, tmp_path, optimization, trigger):
    functions = []
    calls = ["$out=[];error_reporting(0);"]
    expected = []
    cases = [
        ("$a+$b", "3,2", 5), ("$a+$b", "'3',2", 5),
        ("$a+$b", "3,'2'", 5), ("$a+$b", "null,2", 2),
        ("$a+$b", "3,null", 3), ("$a-$b", "3,2", 1),
        ("$a*$b", "3,2", 6), ("$a.$b", "'a','b'", "ab"),
        ("$a|$b", "3,2", 3), ("$a&$b", "3,2", 2),
        ("$a^$b", "3,2", 1), ("$a%$b", "3,2", 1),
        ("++$a", "3,2", 4), ("$a++", "3,2", 3),
        ("++$a", "'3',2", 4), ("$a++", "'3',2", "3"),
        ("$a+$missing", "3,2", 3), ("$missing+$b", "3,2", 2),
        ("$a+[2=>7]", "[1,2],null", [1, 2, 7]),
    ]
    for j, (expr, args, value) in enumerate(cases):
        for alias in ("", "extract(['unused'=>1]);", "$r=&$a;", "$r=&$b;"):
            name = "operand" + str(len(functions))
            functions.append(f"function {name}($a,$b) {{{alias}return {expr};}}")
            calls.append(f"for($i=0;$i<80;$i++)$r={name}({args});$out[]=$r;")
            expected.append(value)
    calls.append("echo json_encode($out);")
    options = ["opcache.optimization_level=" + optimization]
    options += ["opcache.jit_hot_" + key + "=" + ("1" if key == trigger else "0")
                for key in ("func", "loop", "return")]
    result = run_php(run_cli, tmp_path, "\n".join(functions + calls), options=options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("returns", ["1", "2", "3"])
def test_recursive_array_return_shape_guards(run_cli, tmp_path, optimization, returns):
    code = r'''
function rec($n,$a) {
    if(!$n)return $a;
    $unused=$a;
    $b=rec($n-1,$a);
    $b[0]++;
    return $b;
}
function rec_copy($n,$a) {
    if(!$n)return $a;
    $b=rec_copy($n-1,$a);
    $a=$b;
    $a[0]+=2;
    return $a;
}
$out=[];
foreach([[1,2], [0=>1,'x'=>2], [1,2]] as $a) {
    for($i=0;$i<80;$i++)$r=[rec(12,$a),rec_copy(12,$a)];$out[]=$r;
}
echo json_encode($out);
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1",
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=" + returns,
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[13, 2], [25, 2]], [{"0": 13, "x": 2}, {"0": 25, "x": 2}],
        [[13, 2], [25, 2]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("kind", ["undefined_right", "null_right", "null_left", "concat"])
@pytest.mark.parametrize("count", [510, 514, 530])
def test_guard_budget_during_scalar_operations(run_cli, tmp_path, kind, count):
    expr, value, arg = {
        "undefined_right": ("$missing+$http_response_header", 3, "3"),
        "null_right": ("null+$http_response_header", 3, "3"),
        "null_left": ("$http_response_header+null", 3, "3"),
        "concat": ("'x'.$http_response_header", "xab", "'ab'"),
    }[kind]
    code = ("error_reporting(0);function work($http_response_header) {"
            + "".join(f"$r={expr};" for _ in range(count))
            + "return $r;}for($i=0;$i<20;$i++)$r=work(" + arg + ");echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0", "opcache.jit_max_trace_length=1024",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == value
    assert result.stderr == ""


def test_frameless_calls_with_all_argument_counts(run_cli, tmp_path):
    code = r'''
function work($s,$x) {
    return [get_class(new stdClass),abs($x),strtolower($s),ord($s[0]),
            str_repeat($s,2),substr($s,1),substr($s,1,2),strpos($s,'b',0)];
}
for($i=0;$i<100;$i++)$r=work('abc',-7);
echo json_encode($r);
'''
    result = run_php(run_cli, tmp_path, code)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["stdClass", 7, "abc", 97, "abcabc", "bc", "bc", 1]
    assert result.stderr == ""


@pytest.mark.parametrize("kind,count", [("scalar", 510), ("scalar", 520),
                                        ("array", 254), ("array", 260), ("array", 400)])
def test_many_loop_invariant_entry_guards(run_cli, tmp_path, kind, count):
    params = ",".join(f"$a{i}" for i in range(count))
    operand = "[0]" if kind == "array" else ""
    body = "".join(f"$s+=$a{i}{operand};" for i in range(count))
    arg = "[1,2]" if kind == "array" else "1"
    args = ",".join([arg] * count)
    code = (f"function work({params}) {{$s=0;for($j=0;$j<4;$j++){{{body}}}return $s;}}"
            f"for($k=0;$k<10;$k++)$r=work({args});echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_func=0",
        "opcache.jit_hot_return=0", "opcache.jit_max_trace_length=1024",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == 4 * count
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("returns", ["1", "2", "3"])
def test_recursive_return_used_directly_as_array_operand(run_cli, tmp_path, optimization, returns):
    code = r'''
function rec($n) {
    if(!$n)return [1,2];
    return [rec($n-1)[0]+1,2];
}
function hash_rec($n) {
    if(!$n)return [0=>1,'x'=>2];
    return [0=>hash_rec($n-1)[0]+1,'x'=>2];
}
function array_merge_rec($n) {
    if(!$n)return [1,2];
    return array_merge_rec($n-1)+[2=>7];
}
for($i=0;$i<80;$i++)$r=[rec(12),hash_rec(12),array_merge_rec(12)];
echo json_encode($r);
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1",
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=" + returns,
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[13, 2], {"0": 13, "x": 2}, [1, 2, 7]]
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("returns", ["1", "2", "3"])
def test_recursive_return_refines_mixed_array_shapes(run_cli, tmp_path, optimization, returns):
    code = r'''
function rec($n,$flag,array $a) {
    if(!$n)return $flag ? [1,2] : [0=>1,'x'=>2];
    return [rec($n-1,$flag,$a)[0]+$a[0],2];
}
$out=[];
foreach([true,false,true,false] as $flag) {
    for($i=0;$i<80;$i++)$r=rec(20,$flag,[1,2]);$out[]=$r;
}
echo json_encode($out);
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1",
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=" + returns,
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[21, 2]] * 4
    assert result.stderr == ""


@pytest.mark.parametrize("count", [510, 520])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_register_entry_guards_for_straight_line_trace(run_cli, tmp_path, count, optimization):
    params = ",".join(f"$a{i}" for i in range(count))
    # The comparisons and sum each use every parameter, keeping its interval.
    comparisons = "".join(f"if($a{i}<$a{i+1})return -1;" for i in range(0, count, 2))
    expr = "+".join(f"$a{i}" for i in range(count))
    args = ",".join(["1"] * count)
    code = (f"function work({params}) {{{comparisons}return {expr};}}"
            f"for($k=0;$k<20;$k++)$r=work({args});echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=1", "opcache.jit_hot_return=0", "opcache.jit_hot_loop=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == count
    assert result.stderr == ""


@pytest.mark.parametrize("count", [120, 150, 160, 170, 200])
@pytest.mark.parametrize("kind", ["undefined_right", "null_right", "null_left", "concat"])
def test_scalar_guard_after_distinct_receiver_guards(run_cli, tmp_path, count, kind):
    expr, value, arg = {
        "undefined_right": ("$missing+$http_response_header", 3, "3"),
        "null_right": ("null+$http_response_header", 3, "3"),
        "null_left": ("$http_response_header+null", 3, "3"),
        "concat": ("'x'.$http_response_header", "xab", "'ab'"),
    }[kind]
    prefix = "".join(f"$r=$objects[{i}]->p;" for i in range(count))
    tail = f"$r={expr};" * 80
    code = ("error_reporting(0);class Box {public int $p=1;}"
            "function work(array $objects,$http_response_header) {"
            + prefix + tail + "return $r;}"
            + f"$a=[];for($i=0;$i<{count};$i++)$a[]=new Box;"
            + f"for($i=0;$i<30;$i++){{try{{$r=work($a,{arg});}}finally{{$done=1;}}}}"
            + "echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == value
    assert result.stderr == ""


@pytest.mark.parametrize("count", [120, 150, 160, 170, 180, 200, 210, 215])
@pytest.mark.parametrize("kind", ["undefined_right", "null_right", "null_left", "concat"])
def test_scalar_guard_after_many_object_parameters(run_cli, tmp_path, count, kind):
    expr, value, arg = {
        "undefined_right": ("$missing+$http_response_header", 3, "3"),
        "null_right": ("null+$http_response_header", 3, "3"),
        "null_left": ("$http_response_header+null", 3, "3"),
        "concat": ("'x'.$http_response_header", "xab", "'ab'"),
    }[kind]
    params = ",".join(f"$o{i}" for i in range(count)) + ",$http_response_header"
    prefix = "".join(f"$o{i}->p+=1;" for i in range(count))
    if kind == "undefined_right":
        prefix += "$dummy=$http_response_header+1;"
    args = ",".join(["new Box"] * count) + "," + arg
    code = ("error_reporting(0);class Box {public int $p=1;}"
            f"function work({params}) {{" + prefix + f"$r={expr};" * 80
            + "return $r;}" + f"for($i=0;$i<30;$i++){{try{{$r=work({args});}}finally{{$done=1;}}}}"
            + "echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == value
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("returns", ["1", "2", "3"])
def test_mutually_recursive_numeric_return_verification(run_cli, tmp_path, optimization, returns):
    code = r'''
function typed($n): int {if(!$n)return 7;return mixed_return($n-1);}
function mixed_return($n) {return typed($n);}
function typed_float($n): float {if(!$n)return 1.5;return mixed_float($n-1);}
function mixed_float($n) {return typed_float($n);}
for($i=0;$i<100;$i++)$r=[typed(20),typed_float(20)];
echo json_encode($r);
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1",
        "opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=" + returns,
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [7, 1.5]
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_typed_reference_math_and_overloaded_array_operands(run_cli, tmp_path, mode, optimization):
    code = r'''
function ints(int &$a,&$b) {$r=$a+$b;$z=$r+1;return [$r,$z];}
function doubles(float &$a,&$b) {$r=$a+$b;$z=$r+1;return [$r,$z];}
class Box {
    public $p;
    function __construct($p) {$this->p=$p;}
    function &__get($name) {return $this->p;}
    function &get() {return $this->p;}
}
function &ref(&$a) {return $a;}
function unknown($http_response_header,Box $o) {
    return [$http_response_header+$o->missing,$http_response_header+$o->get(),
            $http_response_header+ref($o->p)];
}
function left(Box $o,$http_response_header) {
    return [$o->missing+$http_response_header,$o->get()+$http_response_header,
            ref($o->p)+$http_response_header];
}
$out=[];
foreach([2,2.5,'2'] as $b) {
    $a=3;$f=3.5;
    for($i=0;$i<80;$i++)$r=[ints($a,$b),doubles($f,$b)];$out[]=$r;
}
$o=new Box([0=>9,2=>7]);
for($i=0;$i<80;$i++)$r=[unknown([1,2],$o),left($o,[1,2])];
$out[]=$r;echo json_encode($out);
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[5, 6], [5.5, 6.5]], [[5.5, 6.5], [6, 7]], [[5, 6], [5.5, 6.5]],
        [[[1, 2, 7]] * 3, [{"0": 9, "2": 7, "1": 2}] * 3],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("count", [0, 509, 510, 511])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_phi_guard_after_loop_invariant_entry_guards(run_cli, tmp_path, count, optimization):
    params = ",".join(f"$a{i}" for i in range(count))
    body = "".join(f"$s+=$a{i};" for i in range(count))
    params = "," + params if params else ""
    args = "," + ",".join(["1"] * count) if count else ""
    code = (f"function work(array $input,$x{params}) {{$s=0;"
            f"for($j=0;$j<4;$j++){{$s+=$x;{body}$x=$input['v'];}}return [$s,$x];}}"
            f"for($k=0;$k<20;$k++)$r=work(['v'=>1],1{args});echo json_encode($r);")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [4 * (count + 1), 1]
    assert result.stderr == ""
