import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "1252", "0052", "0152", "1253", "0053"])
def test_low_optimization_trace_tracks_symbol_table_builtins(tmp_path, mode):
    code = r'''
function work($n) {
    $x=1;$y=2;$s=0;
    for($i=0;$i<$n;$i++) {
        extract(['x'=>$i+3,'y'=>$i+4],EXTR_OVERWRITE);
        $a=compact('x','y');$b=get_defined_vars();
        $s+=$a['x']+$a['y']+$b['x'];
    }
    return [$x,$y,$s];
}
for($i=0;$i<60;$i++) $r=work(20);
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [22,23,770]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [("tracing", []), ("1253", []), ("0053", []),
    ("0153", []), ("1254", []), ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.optimization_level=0"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])])
def test_nested_isset_branches_exit_with_temporary_arrays_and_live_keys(tmp_path, mode, options):
    code = r'''
function work(array $a,int $n) {
    $sum=0;
    for($i=0;$i<$n;$i++) {
        $key=$i%4;
        if(isset($a[0][$key])) $sum+=$a[0][$key];else $sum+=10;
        if(!isset($a[1][$key])) $sum+=20;else $sum+=$a[1][$key];
    }
    return [$sum,$key,$a];
}
$out=[];
foreach([[[1,2,3,4],[5,6,7,8]],[[1,null],[5]],
    [[2=>3,3=>4],[1=>6,3=>8]]] as $a) {
    for($i=0;$i<60;$i++) $r=work($a,20);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[180,3,[[1,2,3,4],[5,6,7,8]]],
        [480,3,[[1,None],[5]]],
        [405,3,[{"2":3,"3":4},{"1":6,"3":8}]]]
    assert p.stderr == ""
