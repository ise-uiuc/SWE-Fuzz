import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254", "1202", "1105"])
def test_union_operand_comparisons_with_numeric_and_nonnumeric_fast_paths(tmp_path, mode):
    types = [("float", "3.5", 3.5), ("float|bool", "3.5", 3.5),
             ("float|string", "'3.5'", 3.5), ("int|bool", "3", 3),
             ("int|string", "'3'", 3), ("int|float", "3", 3)]
    functions = []
    calls = ["$out=[];"]
    expected = []
    for a,(left,x,xn) in enumerate(types):
        for b,(right,y,yn) in enumerate(types):
            body = ("$a=$x==$y;$b=$x!=$y;$c=$x<$y;$d=$x<=$y;$s=0;"
                    "if($x==$y) $s+=1;if($x!=$y) $s+=2;"
                    "if($x<$y) $s+=4;if($x<=$y) $s+=8;"
                    "if(!($x==$y)) $s+=16;if(!($x<$y)) $s+=32;"
                    "return [$a,$b,$c,$d,$s];}")
            for ref in ["", "&"]:
                name = f"f{a}_{b}_{int(bool(ref))}"
                functions.append(f"function {name}({left} {ref}$x,{right} $y) {{"+body)
                calls.append(f"$x={x};$y={y};for($i=0;$i<60;$i++) $r={name}($x,$y);$out[]=$r;")
                eq,lt,le = xn==yn,xn<yn,xn<=yn
                expected.append([eq,not eq,lt,le,
                    int(eq)+2*int(not eq)+4*int(lt)+8*int(le)+16*int(not eq)+32*int(not lt)])
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(functions+calls), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
