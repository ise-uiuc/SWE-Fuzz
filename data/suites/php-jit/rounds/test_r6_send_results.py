import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
    ("1253", "0x7FFEBFFF"), ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"),
    ("1254", "0x7FFEBFFF"), ("1202", "0"), ("function", "0"), ("tracing", "0")])
def test_temporary_results_sent_to_direct_dynamic_and_namespace_calls(tmp_path, mode, opt):
    code = r'''
namespace Calls;
function direct($x) {return $x;}
function work($x,$y,$f) {
    return [direct($x+$y),$f($x-$y),direct($x*$y),$f($x|$y),
        direct($x&$y),$f($x^$y),direct($x<<$y),$f($x>>$y),direct($x%$y),
        direct(++$x),$f($x++),direct(--$x),$f($x--),
        direct($a=$x),$f($b=$y),direct('hi'.'!'),$f('a'.'b')];
}
function strings($s,$t,$f) {
    return [direct($s.$t),$f($t.$s),strlen($s.$t),direct($v=$s),
        $f($v=$t),direct($s ? $s : $t),$f($t ?: $s)];
}
$out=[];$f=__NAMESPACE__.'\\direct';
for($i=0;$i<80;$i++) {$a=work(11,3,$f);$b=strings('ab','cd',$f);}
echo json_encode([$a,$b]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[14,8,33,11,3,8,88,1,2,12,12,12,12,11,3,'hi!','ab'],
                                  ['abcd','cdab',4,'ab','cd','ab','cd']]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1202"])
def test_comparison_results_spill_updated_numeric_operands(tmp_path, mode):
    # A CV overwritten by a boolean result previously held a live numeric value.
    code = r'''
function work(int|float $a,int|float $b) {
    $x=$a;$x=($x===$b);$y=$b;$y=($a!==$y);
    $z=$a;$z=($z<$b);$u=$b;$u=($a<=$u);
    $v=$a;$v=($v==$b);$w=$b;$w=($a!=$w);
    return [$x,$y,$z,$u,$v,$w];
}
$out=[];
foreach([[3,3],[3,3.0],[3.0,3],[2.0,3.0],[4.0,3.0]] as [$a,$b]) {
    for($i=0;$i<80;$i++) $r=work($a,$b);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[True,False,False,True,True,False],
        [False,True,False,True,True,False],[False,True,False,True,True,False],
        [False,True,True,True,False,True],[False,True,False,False,False,True]]
    assert p.stderr == ""
