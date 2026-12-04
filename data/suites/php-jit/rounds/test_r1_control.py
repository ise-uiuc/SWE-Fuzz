import json

import pytest

from test_r1_workloads import php_script


CONTROL = r'''
function sw($x) {
    switch($x) {
        case 0: return 10; case 1: return 11; case 2: return 12;
        case 3: return 13; case 4: return 14; case 5: return 15;
        default: return 99;
    }
}
function sparse($x) {
    switch($x) { case -100: return 1; case 20: return 2;
        case 100: return 3; case 1000: return 4; default: return 5; }
}
function words($x) {
    switch($x) { case "a": return 1; case "b": return 2;
        case "c": return 3; case "d": return 4; default: return 5; }
}
function matches($x) {
    return match($x) {0,1=>10, 2=>20, "a"=>30, "b"=>40, default=>99};
}
function types($x) {
    return [is_int($x),is_float($x),is_string($x),is_array($x),is_object($x),
            is_null($x),is_bool($x),is_scalar($x),isset($x),empty($x),
            $x===null,$x===false,$x===true,$x===[],(bool)$x];
}
function sum_array(array $a) {
    $s=0; foreach($a as $key=>$value) { $s+=$value; } return $s;
}
function nested($n) {
    $s=0; $i=0;
    do { for($j=0;$j<4;$j++) { if($j==2) continue; $s+=$i+$j; }
        $i++; if($i>=$n) break;
    } while(true);
    return $s;
}
function logic($a,$b) {
    $c=$a && $b; $d=$a || $b; $e=$a xor $b;
    $f=$a ?: 9; $g=$a ?? 8; return [$c,$d,$e,$f,$g];
}
$out=[];
foreach([0,1,2,3,4,5,20,1000,"a","b",null,false,true] as $x) {
    for($i=0;$i<40;$i++) { $r=[sw($x),sparse($x),words($x),matches($x)]; }
    $out[]=$r;
}
$t=[];
foreach([0,2,0.0,2.5,"","0","a",[],[1],null,false,true] as $x) {
    for($i=0;$i<40;$i++) $r=types($x); $t[]=$r;
}
for($i=0;$i<100;$i++) {
    $a=sum_array([1,2,3]); $b=sum_array(["x"=>4,"y"=>5]);
    $c=sum_array([]); $d=nested(5); $l=logic(null,true);
}
echo json_encode([$out,$t,[$a,$b,$c,$d],$l]),"\n";
'''


@pytest.mark.parametrize("mode,options", [("function",[]),("tracing",[]),
    ("1215",[]),("1235",[]),("1202",[]),
    ("tracing",["opcache.jit_max_loop_unrolls=1"]),
    ("tracing",["opcache.jit_debug=4190214"])])
def test_switch_match_types_and_loop_edges(tmp_path, mode, options):
    p=php_script(tmp_path, CONTROL, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    out,t,loops,logic=json.loads(p.stdout)
    assert out == [[10,5,5,10],[11,5,5,10],[12,5,5,20],[13,5,5,99],
        [14,5,5,99],[15,5,5,99],[99,2,5,99],[99,4,5,99],
        [99,5,1,30],[99,5,2,40],[10,5,5,99],[10,5,5,99],[11,1,1,99]]
    vals=[0,2,0.0,2.5,"","0","a",[],[1],None,False,True]
    expected=[]
    for x in vals:
        truth=bool(x) and x != "0"
        expected.append([type(x) is int,type(x) is float,type(x) is str,
            type(x) is list,False,x is None,type(x) is bool,
            type(x) in (int,float,str,bool),x is not None,not truth,
            x is None,x is False,x is True,type(x) is list and x==[],truth])
    assert t == expected
    assert loops == [6,9,0,50]
    assert logic == [False,True,None,9,8]
