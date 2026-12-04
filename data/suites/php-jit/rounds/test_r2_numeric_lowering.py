import json
import math
import operator

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "0005", "1105", "1202", "1215", "1235"]


@pytest.mark.parametrize("mode", MODES)
def test_float_smart_comparisons_nan_infinity_and_constant_sides(tmp_path, mode):
    operations = [("==", operator.eq), ("!=", operator.ne),
                  ("<", operator.lt), ("<=", operator.le),
                  (">", operator.gt), (">=", operator.ge),
                  ("===", lambda a, b: type(a) is type(b) and a == b),
                  ("!==", lambda a, b: type(a) is not type(b) or a != b)]
    signatures = [("float ", "float "), ("int|float ", "int|float "), ("&", "&")]
    cases = [(3, 2.5), (2.5, 3), (0.0, -0.0), (-2.5, 3.0),
             (3.0, 3.0), (math.nan, 3.0), (3.0, math.nan),
             (math.inf, math.inf), (-math.inf, math.inf)]
    code = ["function truth($v) {return $v;}"]
    expected = []
    for i, (sx, sy) in enumerate(signatures):
        exprs = []
        body = []
        for j, (op, _) in enumerate(operations):
            for lhs, rhs in [("$x", "$y"), ("$x", "3.0"), ("3.0", "$y")]:
                expr = f"{lhs} {op} {rhs}"
                exprs.append(expr)
                body.append(f"if ({expr}) $bits[] = 1; else $bits[] = 0;")
                body.append(f"if (!truth({expr})) $bits[] = 2; else $bits[] = 3;")
        code.append(f"function f{i}({sx}$x,{sy}$y) {{ $bits=[];" +
                    "".join(body) + "return [$bits,[" + ",".join(exprs) + "]];}")
    code.append("$out=[];")
    def literal(x):
        if math.isnan(x):
            return "NAN"
        if math.isinf(x):
            return "INF" if x > 0 else "-INF"
        return repr(x)
    for i, (sx, sy) in enumerate(signatures):
        for x, y in cases:
            code.append(f"$x={literal(x)};$y={literal(y)};"
                        f"for($i=0;$i<80;$i++) $r=f{i}($x,$y);$out[]=$r;")
            xx = float(x) if sx == "float " else x
            yy = float(y) if sy == "float " else y
            values = [fn(a, b) for _, fn in operations
                      for a, b in [(xx, yy), (xx, 3.0), (3.0, yy)]]
            expected.append([[n for v in values for n in [1 if v else 0, 3 if v else 2]], values])
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_numeric_expressions_sent_directly_and_chained_assignments(tmp_path, mode):
    code = r'''
function sink($x) {return $x;}
function calc(int|float $x,int|float $y) {
    $a="old"; $b=[1]; $c=(object)["x"=>2];
    $r1=sink($x+$y); $r2=sink($x-$y); $r3=sink($x*$y);
    $r4=sink($x+0.5); $r5=sink(0.5-$y); $r6=sink($x*0.5);
    $d=($a=$x+1); $e=($b=$x+0.5); $f=($c=$y+2);
    $r7=sink(++$a); $r8=sink($a++); $r9=sink(--$a); $r10=sink($a--);
    $r11=sink(++$b); $r12=sink($b++); $r13=sink(--$b); $r14=sink($b--);
    return [$r1,$r2,$r3,$r4,$r5,$r6,$d,$e,$f,
            $r7,$r8,$r9,$r10,$r11,$r12,$r13,$r14,$a,$b,$c];
}
$out=[];
foreach([[3,2],[3.5,2],[3,2.5],[3.5,2.5]] as [$x,$y]) {
    for($i=0;$i<100;$i++) $r=calc($x,$y);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    expected = []
    for x, y in [(3, 2), (3.5, 2), (3, 2.5), (3.5, 2.5)]:
        a, b, c = x + 1, x + .5, y + 2
        expected.append([x+y, x-y, x*y, x+.5, .5-y, x*.5, a, b, c,
                         a+1, a+1, a+1, a+1, b+1, b+1, b+1, b+1, a, b, c])
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_integer_shifts_modulo_and_bitwise_constant_positions(tmp_path, mode):
    code = []
    operations = [("<<", lambda x, y: (x << y) if y < 64 else 0),
                  (">>", lambda x, y: (x >> y) if y < 64 else (-1 if x < 0 else 0)),
                  ("%", lambda x, y: x - math.trunc(x / y) * y),
                  ("|", operator.or_), ("&", operator.and_), ("^", operator.xor)]
    for i, sig in enumerate(["int ", "", "&"]):
        exprs = [expr for op, _ in operations
                 for expr in [f"$x {op} $y", f"$x {op} 2", f"8 {op} $y"]]
        code.append(f"function f{i}({sig}$x,{sig}$y) {{return [" + ",".join(exprs) + "];}")
    code.append("$out=[];")
    expected = []
    # PHP shifts use the machine word width; counts of 64 or more yield zero/sign bits.
    for i in range(3):
        for x, y in [(11, 1), (-11, 2), (3, 63), (3, 64), (-3, 65)]:
            code.append(f"$x={x};$y={y};for($i=0;$i<80;$i++) $r=f{i}($x,$y);$out[]=$r;")
            row = [fn(a, b) for _, fn in operations for a, b in [(x, y), (x, 2), (8, y)]]
            # PHP integer left shift wraps at the machine word width.
            row = [((v + 2**63) % 2**64) - 2**63 for v in row]
            expected.append(row)
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
