import json

import pytest

from test_r1_workloads import php_script


CONFIGS = [(mode, opt) for mode in ["function", "tracing", "1253", "0053"]
           for opt in ["0", "0x7FFEBFFF"]]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_identity_short_circuit_values_and_disjoint_operand_types(tmp_path, mode, opt):
    cases = [("null", "null", None), ("false", "false", False),
             ("true", "true", True), ("bool", "true", True),
             ("int", "3", 3), ("float", "3.0", 3.0),
             ("array", "[]", []), ("string", "'3'", "3")]
    code = ["function keep($x) {return $x;}", "$out=[];"]
    expected = []
    declarations = []
    for a, (ta, va, xa) in enumerate(cases):
        for b, (tb, vb, xb) in enumerate(cases):
            equal = type(xa) is type(xb) and xa == xb
            name = f"same_{a}_{b}"
            declarations.append(f"function {name}({ta} $x,{tb} $y) {{"
                "$r=[];$r[]=$x===$y;$r[]=$x!==$y;"
                "$r[]=($x===$y)&&keep(7);$r[]=($x!==$y)&&keep(7);"
                "$r[]=($x===$y)||keep(false);$r[]=($x!==$y)||keep(false);"
                "if($x===$y) $r[]=11;else $r[]=12;"
                "if($x!==$y) $r[]=13;else $r[]=14;return $r;}")
            code.append(f"for($j=0;$j<40;$j++) $r={name}({va},{vb});$out[]=$r;")
            expected.append([equal, not equal, equal, not equal, equal, not equal,
                             11 if equal else 12, 14 if equal else 13])
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + code), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_constant_strlen_and_empty_array_comparisons_in_loop_registers(tmp_path, mode, opt):
    code = r'''
function constants($n,array $a) {
    $sum=0;$truth=[];
    for($i=0;$i<$n;$i++) {
        $sum+=strlen('');$sum+=strlen('abc');$sum+=strlen("a\0bc");
        $truth=[$a===[],[]===$a,$a!==[],[]!==$a,
                ($a===[])&&strlen('abc'),([]!==$a)||strlen('')];
    }
    return [$sum,$truth];
}
$out=[];
foreach([[],[1],['k'=>2]] as $a) {
    for($j=0;$j<50;$j++) $r=constants(20,$a);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[140, [True, True, False, False, True, False]],
                                  [140, [False, False, True, True, False, True]],
                                  [140, [False, False, True, True, False, True]]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_numeric_register_compared_to_mixed_type_and_boolean_results(tmp_path, mode, opt):
    code = r'''
function compare(int $seed,int|float|string|bool $other) {
    $x=$seed+1;$y=$seed+0.5;
    $a=$x===$other;$b=$other===$x;$c=$y!==$other;$d=$other!==$y;
    $e=($x===$other)&&($y!==$other);
    $f=($other!==$x)||($other===$y);
    return [$x,$y,$a,$b,$c,$d,$e,$f];
}
$out=[];
foreach([4,4.0,'4',true,3.5] as $v) {
    for($j=0;$j<60;$j++) $r=compare(3,$v);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [4, 3.5, True, True, True, True, True, False],
        *[[4, 3.5, False, False, True, True, False, True]] * 3,
        [4, 3.5, False, False, False, False, False, True],
    ]
    assert p.stderr == ""
