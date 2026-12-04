"""Exercise trace type refinement through real PHP CLI workloads."""
import json

import pytest

from test_r10_property_guards import run_php
from test_r1_workloads import ARITHMETIC, ARRAYS, OBJECTS
from test_r0 import CASES as OPCODE_CASES


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("code,expected", [
    (ARITHMETIC, [[14, 8, 33, 11 / 3, 2, 121, 45, 8, 15, -3,
                  False, True, False, False, True, True, False, True, 1, False, True],
                 [3.75, 1.25, 3.125, 2, 2.5, 2.5, False, False, False, True, True],
                 [7, 8, 10, 9, 9, 8]]),
    (ARRAYS, [[41, [6, 9, 4, 5, 18], [1, 2, 3], True, True, 99, [1, 2, 3, 4], 5],
             ["b:aZcd!?", 5, True, True, 98, "A", 1, "Zc"], [3, 9, 3, 200, 200]]),
    (OBJECTS, [1175, [6, 7, True, False, 5], 12, [3, "xy", True], 6, 36,
               [7, True, 6], 12, 18, 8, True, True]),
])
def test_trace_operand_types(run_cli, tmp_path, mode, optimization, code, expected):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("entry", ["function", "loop"])
def test_value_arguments_with_indirect_local_access(run_cli, tmp_path, optimization, entry):
    # SEND_VAL uses constants or expression temporaries. CV arguments instead
    # use SEND_VAR, even when dynamic variable access makes the CV aliased.
    code = r'''
function take($v) {return $v;}
function calls($x, $n) {
    $name='x';$$name=$x;
    for($j=0;$j<$n;$j++) {
        $r=[take(7),take($x+1),take(strlen((string)$x)),
            take($x),take($GLOBALS['number']),take($x>2?true:false)];
    }
    return $r;
}
$GLOBALS['number']=9;
for($i=0;$i<100;$i++) $r=calls(3,20);
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\n";
'''
    options = ["opcache.optimization_level=" + optimization]
    if entry == "loop":
        options += ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]
    result = run_php(run_cli, tmp_path, code, options=options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[7, 4, 1, 3, 9, True], True]
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("entry", ["function", "loop"])
def test_foreach_iterator_with_aliased_array_and_loop_values(run_cli, tmp_path, optimization, entry):
    # The array and value CVs can be aliased; FE_FETCH_R's iterator remains a
    # temporary. Packed/hash arrays and nested iterators exercise both forms.
    code = r'''
function walk($a) {
    $name='a';$$name=$a;
    $ref=&$a;$sum=0;$inner=0;$keys=[];
    foreach($a as $k=>$v) {
        $sum+=$v;$keys[]=$k;
        $inner=0;foreach([$v,$v+1] as $vv) $inner+=$vv;
    }
    return [$sum,$keys,$inner,$ref];
}
$out=[];
foreach([[1,2,3],['a'=>1,'b'=>2,'c'=>3],[]] as $input) {
    for($i=0;$i<100;$i++) $r=walk($input);
    $out[]=$r;
}
echo json_encode([$out,opcache_get_status(false)['jit']['on']]),"\n";
'''
    options = ["opcache.optimization_level=" + optimization]
    if entry == "loop":
        options += ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]
    result = run_php(run_cli, tmp_path, code, options=options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[6, [0, 1, 2], 7, [1, 2, 3]],
         [6, ["a", "b", "c"], 7, {"a": 1, "b": 2, "c": 3}],
         [0, [], 0, []]], True]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("alias", [False, True])
def test_fresh_opcode_operands_and_type_errors(run_cli, tmp_path, mode, optimization, alias):
    # Reuse the existing input matrix, but launch every PHP workload through
    # run_cli. Each helper's first operation encounters an unrefined operand.
    parts = [r'''
function take($x) {return $x;}
function mutate(&$x) {return ++$x;}
class KeyBox implements ArrayAccess {
    public function __construct(public $p) {}
    public function &offsetGet(mixed $k): mixed {return $this->p;}
    public function offsetSet(mixed $k,mixed $v): void {$this->p=$v;}
    public function offsetExists(mixed $k): bool {return true;}
    public function offsetUnset(mixed $k): void {}
}
set_error_handler(function() {return true;});
$alias_name='indirect';$out=[];
''']
    setup = "$name=$GLOBALS['alias_name'];$$name=1;" if alias else ""
    for index, (args, body, expression, expected) in enumerate(OPCODE_CASES):
        parts.append(f"function case{index}($x,$y,$z) {{"
                     f"{setup}{body}return {expression};}}")
        parts.append(f"for($i=0;$i<100;$i++) {{try {{$r=case{index}({args});}}"
                     "catch(Throwable $e) {$r=get_class($e);}}$out[]=$r;")
    parts.append('echo "\\nRESULT:",json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(parts), mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_hot_func=2", "opcache.jit_hot_return=2"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout.split("\nRESULT:", 1)[1]) == [
        case[3] for case in OPCODE_CASES]
    assert result.stderr == ""
