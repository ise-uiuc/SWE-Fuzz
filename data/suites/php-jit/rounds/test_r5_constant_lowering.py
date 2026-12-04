import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254", "1202"])
def test_constant_match_comparisons_and_trace_switch_tables_without_folding(tmp_path, mode):
    # A single arm uses IS_IDENTICAL; tables with two arms use MATCH.
    literals = ["3", "3.0", "'three'", "[1,2]", "null", "false", "true"]
    code = []
    for i, lit in enumerate(literals):
        code.append(f"function f{i}() {{return ["
                    f"match({lit}) {{{lit}=>1,default=>2}},"
                    f"match({lit}) {{'absent'=>1,default=>2}},"
                    f"match({lit}) {{false=>3,true=>4,default=>5}},"
                    f"match({lit}) {{1=>6,3=>7,default=>8}},"
                    f"match({lit}) {{'three'=>9,'four'=>10,default=>11}}];}}")
    code.append("$out=[];")
    for i in range(len(literals)):
        code.append(f"for($k=0;$k<60;$k++) $r=f{i}();$out[]=$r;")
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[1,2,5,7,11],[1,2,5,8,11],[1,2,5,8,9],
                                  [1,2,5,8,11],[1,2,5,8,11],[1,2,3,8,11],[1,2,4,8,11]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1253", "0053", "1235"])
def test_range_constrained_integer_and_float_math_and_assignments(tmp_path, mode):
    code = r'''
function bounded(int|float $x,int|float $y) {
    if($x>=-10 && $x<=10 && $y>=-10 && $y<=10) {
        $a=$x+$y;$b=$x-$y;$c=$x*$y;
        $x+=$y;$x-=$y;$x*=$y;
        return [$a,$b,$c,$x];
    }
    return 'outside';
}
function decrement(int|float $n) {
    $a=$n;$b=$n;$c=$n;$d=$n;
    for($i=0;$i<20;$i++) {
        if($a>0) --$a;if($b>0) $b--;
        if($c<0) ++$c;if($d<0) $d++;
    }
    return [$a,$b,$c,$d];
}
$out=[];
foreach([[3,2],[-3,2],[3,-2],[-3,-2],[3.5,2],[3,2.5],[-3.5,-2.5],[11,2]] as [$x,$y]) {
    for($k=0;$k<80;$k++) $r=bounded($x,$y);$out[]=$r;
}
foreach([5,-5,5.0,-5.0] as $n) {
    for($k=0;$k<80;$k++) $r=decrement($n);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[x+y,x-y,x*y,x*y] for x,y in
        [(3,2),(-3,2),(3,-2),(-3,-2),(3.5,2),(3,2.5),(-3.5,-2.5)]] + [
        'outside',[0,0,5,5],[-5,-5,0,0],[0,0,5,5],[-5,-5,0,0]]
    assert p.stderr == ""
