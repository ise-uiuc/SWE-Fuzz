import json
import operator

import pytest

from test_r1_workloads import php_script


CONFIGS = [(m, o) for m in ["function", "tracing", "1253", "0053", "0153", "1254"]
           for o in ["0x7FFEBFFF", "0"]]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_scalar_comparisons_keep_numeric_operands_live_in_registers(tmp_path, mode, opt):
    # Returning one scalar avoids INIT_ARRAY uses that prevent register allocation.
    operations = [("===", lambda x, y: type(x) is type(y) and x == y),
                  ("!==", lambda x, y: type(x) is not type(y) or x != y),
                  ("==", operator.eq), ("!=", operator.ne),
                  ("<", operator.lt), ("<=", operator.le)]
    declarations = []
    calls = ["$out=[];"]
    expected = []
    for j, (op, fn) in enumerate(operations):
        for floating in [False, True]:
            x = 3.5 if floating else 4
            seed_type, increment = ("float", "0.5") if floating else ("int", "1")
            numeric = f"$seed+{increment}" if floating else "($seed&15)+1"
            for swapped in [False, True]:
                for branch in [False, True]:
                    name = f"f_{j}_{int(floating)}_{int(swapped)}_{int(branch)}"
                    expression = f"$other {op} $x" if swapped else f"$x {op} $other"
                    body = f"if({expression}) return 11;return 12;" if branch else f"return {expression};"
                    declarations.append(f"function {name}({seed_type} $seed,int|float|string $other) {{"
                                        f"$x={numeric};{body}}}")
                    for literal, val in [("4", 4), ("4.0", 4.0), ("3.5", 3.5)]:
                        calls.append(f"for($i=0;$i<60;$i++) $r={name}(3,{literal});$out[]=$r;")
                        truth = fn(val, x) if swapped else fn(x, val)
                        expected.append((11 if truth else 12) if branch else truth)
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_scalar_arithmetic_spills_numeric_operands_for_mixed_slow_paths(tmp_path, mode, opt):
    declarations = []
    calls = ["$out=[];"]
    expected = []
    operations = [("+", operator.add), ("-", operator.sub), ("*", operator.mul),
                  ("|", operator.or_), ("&", operator.and_), ("^", operator.xor),
                  ("<<", operator.lshift), (">>", operator.rshift), ("%", operator.mod)]
    for j, (op, fn) in enumerate(operations):
        for swapped in [False, True]:
            name = f"f_{j}_{int(swapped)}"
            expression = f"$other {op} $x" if swapped else f"$x {op} $other"
            declarations.append(f"function {name}(int $seed,int|float|string|bool $other) {{"
                                f"$x=($seed&15)+1;return ({expression})+1;}}")
            for literal, val in [("3", 3), ("3.0", 3), ("'3'", 3), ("true", 1)]:
                calls.append(f"for($i=0;$i<60;$i++) $r={name}(3,{literal});$out[]=$r;")
                expected.append((fn(val, 4) if swapped else fn(4, val)) + 1)
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_array_reads_use_computed_keys_and_guard_scalar_result_types(tmp_path, mode, opt):
    code = r'''
function read(array $a,int $seed) {$key=($seed&15)+3;return $a[$key]+1;}
function optional(array $a,int $seed) {$key=($seed&15)+3;return ($a[$key]??5)+1;}
function length(string $s) {$n=strlen($s);return $n+1;}
$warnings=[];set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$out=[];
foreach([[3=>4],[3=>4.5],[3=>'4'],[3=>null],[],[20=>4]] as $a) {
    for($i=0;$i<60;$i++) {$r=read($a,0);$s=optional($a,0);}$out[]=[$r,$s];
}
for($i=0;$i<60;$i++) $n=length('abcdef');$out[]=$n;
echo json_encode([$out,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[5, 5], [5.5, 5.5], [5, 5], [1, 6], [1, 6], [1, 6], 7],
                                  {"Undefined array key 3": 120}]
    assert p.stderr == ""
