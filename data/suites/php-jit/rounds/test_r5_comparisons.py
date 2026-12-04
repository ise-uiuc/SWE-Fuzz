import json
import operator

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "1105", "1005", "1202", "1253", "0053", "tracing"])
def test_float_string_union_comparisons_and_shared_successors(tmp_path, mode):
    ops = [("==", operator.eq), ("!=", operator.ne), ("<", operator.lt),
           ("<=", operator.le), ("===", operator.eq), ("!==", operator.ne)]
    signatures = [("float|string ", "int|string "), ("int|string ", "float|string "),
                  ("float|string ", "float|string "), ("float|string ", ""),
                  ("", "float|string "), ("float|string ", "float|string ")]
    code = []
    for j, (left, right) in enumerate(signatures):
        body = []
        for op, _ in ops:
            body.append(f"$a[]=($x {op} $y);")
            body.append(f"$a[]=($x {op} $y) && $flag;")
            body.append(f"$a[]=($x {op} $y) || $flag;")
            # Empty arms make both control-flow successors join immediately.
            body.append(f"if($x {op} $y) {{}} else {{}}")
        code.append(f"function f{j}({left}$x,{right}$y,$flag) {{$a=[];" +
                    "".join(body) + "return $a;}")
    code.append("$out=[];")
    expected = []
    for j, (left, right) in enumerate(signatures):
        for x, y in [(3, 2), (2, 3), (3, 3)]:
            for flag in [True, False]:
                code.append(f"for($i=0;$i<60;$i++) $r=f{j}({x},{y},{str(flag).lower()});$out[]=$r;")
                xx = float(x) if left.startswith("float") else x
                yy = float(y) if right.startswith("float") else y
                row = []
                for op, fn in ops:
                    v = fn(xx, yy)
                    if op == "===":
                        v = type(xx) is type(yy) and xx == yy
                    elif op == "!==":
                        v = type(xx) is not type(yy) or xx != yy
                    row.extend([v, v and flag, v or flag])
                expected.append(row)
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "1253", "0053"])
def test_range_proven_comparisons_and_empty_array_identity(tmp_path, mode):
    code = r'''
function ranges($n) {
    $a=[];
    for($i=0;$i<$n;$i++) {
        if($i>=0 && $i<5) {
            $a[]=[$i===8,$i!==8,$i<=8,$i>8,$i<8,$i>=8,
                  8===$i,8!==$i,8<=$i,8>$i,8<$i,8>=$i,
                  ($i<8)&&true,($i>8)||false];
        }
    }
    return $a;
}
function arrays(array $a) {
    $r=[$a===[],[]===$a,$a!==[],[]!==$a];
    if([]===$a) $r[]=1;else $r[]=2;
    if($a!==[]) $r[]=3;else $r[]=4;
    return $r;
}
$out=[];
for($k=0;$k<60;$k++) $r=ranges(10);$out[]=$r;
foreach([[],[1],['a'=>2]] as $a) {
    for($k=0;$k<60;$k++) $r=arrays($a);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0x7FFEBFFF"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[False,True,True,False,True,False,
                                    False,True,False,True,False,True,True,False]]*5,
                                  [True,True,False,False,1,4],
                                  [False,False,True,True,2,3],
                                  [False,False,True,True,2,3]]
    assert p.stderr == ""
