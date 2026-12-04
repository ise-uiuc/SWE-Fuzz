import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [(m, opt) for m in
    ["function", "tracing", "1202", "0005", "1252", "1253", "1235"]
    for opt in ["0", "0x7FFEBFFF"]])
def test_typed_boolean_branches_short_circuit_and_reference_operands(tmp_path, mode, opt):
    groups = [
        ("string ", ['""', '"0"', '"x"'], [False, False, True]),
        ("?array ", ["null", "[]", "[1]"], [False, False, True]),
        ("int|float ", ["0", "2", "0.0", "2.5"], [False, True, False, True]),
        ("?bool ", ["null", "false", "true"], [False, False, True]),
        ("true ", ["true"], [True]),
        ("false ", ["false"], [False]),
        ("&", ["null", "false", "true", "0", "2", "0.0", "2.5", '""',
               '"0"', '"x"', "[]", "[1]", "new stdClass", "$stream"],
              [False, False, True, False, True, False, True, False, False, True,
               False, True, True, True]),
    ]
    code = []
    for i, (sig, _, _) in enumerate(groups):
        code.append(f'''function f{i}({sig}$x,bool $y) {{
            $bits=0; if($x) $bits|=1; if(!$x) $bits|=2;
            $a=$x && $y; $b=$x || $y;
            $c=($x===$y) && $y; $d=($x!==$y) || $y;
            $e=($x==$y) && $y; $f=($x!=$y) || $y;
            return [$bits,!$x,(bool)$x,$a,$b,$c,$d,$e,$f];
        }}''')
    code.append('$stream=fopen("php://memory","w+");$out=[];')
    expected = []
    for i, (_, literals, truths) in enumerate(groups):
        for literal, truth in zip(literals, truths):
            for y in [True, False]:
                yy = "true" if y else "false"
                code.append(f"$x={literal};for($i=0;$i<80;$i++) $r=f{i}($x,{yy});$out[]=$r;")
                is_bool = literal in ["true", "false"]
                identical = is_bool and truth == y
                expected.append([1 if truth else 2, not truth, truth, truth and y,
                                 truth or y, identical and y, not identical or y,
                                 (truth == y) and y, (truth != y) or y])
    code.append('fclose($stream);echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1252", "0005"])
def test_nan_boolean_warning_and_exception_after_float_warmup(tmp_path, mode):
    code = r'''
function cast_nan(float $x) {return (bool)$x;}
function not_nan(float $x) {return !$x;}
function branch_nan(float $x) {if($x) return 1;return 2;}
for($i=0;$i<80;$i++) {cast_nan(2.5);not_nan(2.5);branch_nan(2.5);}
$messages=[];
set_error_handler(function($n,$m) use (&$messages) {$messages[]=[$n,$m];return true;});
$out=[cast_nan(NAN),not_nan(NAN),branch_nan(NAN)];
set_error_handler(function($n,$m) {throw new ErrorException($m,0,$n);});
$errors=[];
foreach(["cast_nan","not_nan","branch_nan"] as $f) {
    try {$f(NAN);} catch(Throwable $e) {$errors[]=[get_class($e),$e->getMessage()];}
}
echo json_encode([$out,$messages,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    warning = "unexpected NAN value was coerced to bool"
    assert json.loads(p.stdout) == [[True, False, 1], [[2, warning]]*3,
                                  [["ErrorException", warning]]*3]
    assert p.stderr == ""
