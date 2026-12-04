import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254", "1202"])
def test_arithmetic_with_union_types_that_exclude_integer_fast_paths(tmp_path, mode):
    # Unlike mixed, these unions allow only one numeric fast path per operand.
    types = [("float", "3.5", 3.5), ("float|bool", "3.5", 3.5),
             ("float|string", "'3.5'", 3.5), ("int|bool", "true", 1),
             ("int|string", "'3'", 3), ("int|float", "3", 3)]
    functions = []
    calls = ["$out=[];"]
    expected = []
    for a,(left,x,xn) in enumerate(types):
        for b,(right,y,yn) in enumerate(types):
            functions.append(f"function f{a}_{b}({left} $x,{right} $y) {{"
                             "$a=$x+$y;$b=$x-$y;$c=$x*$y;"
                             "$u=$x;$u+=$y;$v=$x;$v-=$y;$w=$x;$w*=$y;"
                             "return [$a,$b,$c,$u,$v,$w];}")
            calls.append(f"for($i=0;$i<60;$i++) $r=f{a}_{b}({x},{y});$out[]=$r;")
            expected.append([xn+yn,xn-yn,xn*yn]*2)
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(functions+calls), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
    ("1253", "0x7FFEBFFF"), ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"),
    ("1254", "0x7FFEBFFF"), ("function", "0"), ("tracing", "0")])
def test_loop_ranges_cross_integer_boundaries_in_both_directions(tmp_path, mode, opt):
    operations = ["$x=$x+2;", "$x=$x-2;", "$x+=2;", "$x-=2;",
                  "$x=$x+$y;", "$x=$x-$y;", "$x+=$y;", "$x-=$y;",
                  "++$x;", "--$x;", "$x++;", "$x--;"]
    functions = []
    calls = ["$out=[];"]
    for j,op in enumerate(operations):
        functions.append(f"function f{j}(int $seed,int $y) {{"
                         f"$x=$seed;for($i=0;$i<8;$i++) {{{op}}}"
                         "return [gettype($x),sprintf('%.0f',$x),$x>$seed,$x<$seed];}")
        seed = "PHP_INT_MIN+3" if j%2 else "PHP_INT_MAX-3"
        calls.append(f"for($k=0;$k<60;$k++) $r=f{j}({seed},2);$out[]=$r;")
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(functions+calls), mode,
                   ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    # Double conversion rounds the nearby integer seed to the same power of two.
    assert json.loads(p.stdout) == [["double", str(-(2**63) if j%2 else 2**63), False, False]
                                  for j in range(12)]
    assert p.stderr == ""
