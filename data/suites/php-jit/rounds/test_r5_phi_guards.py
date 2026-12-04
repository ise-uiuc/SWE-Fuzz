import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("1253", "0x7FFEBFFF"),
    ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"), ("1254", "0x7FFEBFFF"),
    ("tracing", "0"), ("1253", "0")])
def test_loop_phi_guards_after_numeric_and_string_updates(tmp_path, mode, opt):
    # Each back edge has a different definition of the guarded loop variable.
    cases = [
        ("$x+=2;", 25), ("$x-=2;", -23), ("$x*=2;", 4096),
        ("$x+=2.0;", 25), ("$x-=2.0;", -23), ("$x*=2.0;", 4096),
        ("$x+='2';", 25), ("$x-='2';", -23), ("$x*='2';", 4096),
        ("$x=2+$x;", 25), ("$x=2-$x;", 1), ("$x=2*$x;", 4096),
        ("$x=$x+2;", 25), ("$x=$x-2;", -23), ("$x=$x*2;", 4096),
        ("++$x;", 13), ("--$x;", -11), ("$x++;", 13), ("$x--;", -11),
        ("$x+= $y;", 25), ("$x-= $y;", -23), ("$x*= $y;", 4096),
    ]
    code = []
    for j, (update, _) in enumerate(cases):
        code.append(f"function f{j}($x,$y,$n) {{$i=0;do {{"
                    f"if (!is_int($x)) $x=(int)$x; {update}"
                    "}while(++$i<$n);return $x;}")
        code.append(f"function r{j}($x,&$y,$n) {{$i=0;do {{"
                    f"if (!is_int($x)) $x=(int)$x; {update}"
                    "}while(++$i<$n);return $x;}")
    code.append("$out=[];$y=2;")
    for j, _ in enumerate(cases):
        for prefix in ["f", "r"]:
            code.append(f"for($k=0;$k<60;$k++) $v={prefix}{j}(1,$y,12);$out[]=$v;")
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [v for _, v in cases for _ in range(2)]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254"])
def test_adjacent_comparisons_with_repeated_operands_and_post_updates(tmp_path, mode):
    code = r'''
function work($x,$y,$n) {
    $a=0;$b=0;$c=0;$d=0;
    for($i=0;$i<$n;$i++) {
        if($x<=$y) {if($x<=$y) $a++;}
        if($x===$y) {if($x!==$y) $b+=100;else $b++;}
        if($x!==$y) {if($x===$y) $c+=100;else $c++;}
        if($x<$y) {if($x<=$y) $d++;}
        if($x<=4) {if($x<=5) $a++;}
        if(4<=$y) {if(5<=$y) $d++;}
    }
    return [$a,$b,$c,$d];
}
function updates($n) {
    $i=$n;$j=$n;$k=$n;$l=$n;$a=0;$b=0;$c=0;$d=0;
    while(0<$i--) $a++;while($j-->0) $b++;
    while(0<--$k) $c++;while(--$l>0) $d++;
    return [$a,$b,$c,$d,$i,$j,$k,$l];
}
$out=[];
foreach([[3,3],[3,5],[6,3],[3.0,3.0],[3.0,5],[6,3.0]] as [$x,$y]) {
    for($r=0;$r<60;$r++) $v=work($x,$y,20);$out[]=$v;
}
for($r=0;$r<60;$r++) $v=updates(20);$out[]=$v;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[40,20,0,0],[40,0,20,40],[0,0,20,0],
                                  [40,20,0,0],[40,0,20,40],[0,0,20,0],
                                  [20,20,19,19,-1,-1,0,0]]
    assert p.stderr == ""
