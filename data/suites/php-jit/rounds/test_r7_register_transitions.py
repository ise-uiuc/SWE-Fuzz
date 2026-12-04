import json

import pytest

from test_r1_workloads import php_script


CONFIGS = [(mode, opt)
           for mode in ["function", "tracing", "1253", "0053", "0153", "1254"]
           for opt in ["0x7FFEBFFF", "0"]]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_numeric_copies_across_calls_and_memory_uses(tmp_path, mode, opt):
    # Copying a CV creates another SSA definition. Uses on either side of the
    # copy can independently require a PHP variable slot or a numeric register.
    cases = [
        ("$y=$x;$seen=$f($x);return $y+$seen;", lambda x, ref: 2*x+1),
        ("$seen=$f($x);$y=$x;return $x+$y+$seen;",
         lambda x, ref: 3*x+(3 if ref else 1)),
        ("$f($y=$x);return $x+$y;", lambda x, ref: 2*x),
        ("$f($x);$y=$x;return $y+1;", lambda x, ref: x+ref+1),
        ("$y=$x;$box->p=$x;return $y+$box->p;", lambda x, ref: 2*x),
        ("$box->p=$x;$y=$x;return $y+$x+$box->p;", lambda x, ref: 3*x),
        ("$a=[$x];$y=$x;return $y+$x+$a[0];", lambda x, ref: 3*x),
        ("$y=$x;$a=[$x];return $y+$x+$a[0];", lambda x, ref: 3*x),
        ("$y=$x;$z=$x;return $x+$y+$z;", lambda x, ref: 3*x),
        ("$y=$flag?$x:0;$a=[$x];return $y+$a[0];",
         lambda x, ref: 2*x),
        ("$a=[$x];$y=$flag?$x:0;return $y+$x;", lambda x, ref: 2*x),
        ("$y=$x;$box->p=$y;$z=$y;return $z+$x;", lambda x, ref: 2*x),
    ]
    definitions = ["class Box {public $p;}",
                   "function plain($x) {return $x+1;}",
                   "function mutate(&$x) {$x+=1;return $x;}"]
    calls = ["$out=[];"]
    expected = []
    for floating in [False, True]:
        numeric = "$seed+0.5" if floating else "($seed&15)+1"
        signature = "float" if floating else "int"
        value = 3.5 if floating else 4
        for j, (body, result) in enumerate(cases):
            name = f"copy_{int(floating)}_{j}"
            definitions.append(f"function {name}({signature} $seed,$f,Box $box,bool $flag) {{"
                               f"$x={numeric};{body}}}")
            for callback, ref in [("plain", False), ("mutate", True)]:
                # An assignment expression is a value, not a reference argument.
                if j == 2 and ref:
                    continue
                calls.append(f"for($i=0;$i<80;$i++) $r={name}(3,'{callback}',new Box,true);"
                             "$out[]=$r;")
                expected.append(result(value, ref))
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(definitions + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_scalar_loop_values_survive_alternating_call_and_branch_exits(tmp_path, mode, opt):
    code = r'''
function plain($x) {return $x+1;}
function twice($x) {return $x*2;}
function work(int $seed,array $flags,$f) {
    $x=($seed&15)+1;$y=1.5;$sum=0;
    for($i=0;$i<40;$i++) {
        $a=$x;$b=$y;
        if($flags[$i]) {
            $x=$f($a);$y=$b+0.5;
        } else {
            $x=$a-1;$y=$b-0.5;
        }
        $sum+=$x+$y;
        $x&=15;
    }
    return $sum+$x+$y;
}
$out=[];
foreach([array_fill(0,40,true),array_fill(0,40,false),
         array_map(fn($i)=>($i%3)==0,range(0,39)),array_fill(0,40,true)] as $flags) {
    foreach(['plain','twice','plain'] as $f) {
        for($r=0;$r<60;$r++) $v=work(3,$flags,$f);$out[]=$v;
    }
}
echo json_encode($out),"\n";
'''
    expected = []
    for flags in [[True]*40, [False]*40, [i % 3 == 0 for i in range(40)], [True]*40]:
        for callback in ["plain", "twice", "plain"]:
            x, y, total = 4, 1.5, 0
            for flag in flags:
                if flag:
                    x = x+1 if callback == "plain" else x*2
                    y += 0.5
                else:
                    x -= 1
                    y -= 0.5
                total += x+y
                x &= 15
            expected.append(total+x+y)
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
