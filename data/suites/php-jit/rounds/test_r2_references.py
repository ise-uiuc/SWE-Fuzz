import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1215", "1235", "1202", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_assignment_expression_to_typed_references(tmp_path, mode):
    code = r'''
class Cell { public int $i=1; public float $f=1.0; public string $s="old"; }
function val($x) { return $x; }
function &ref(&$x) { return $x; }
function assign(&$x,$v) {
    $a=($x=$v); $b=($x=val($v)); $c=($x=$v+2);
    $d=($x=ref($v)); $e=($x=7);
    return [$a,$b,$c,$d,$e,$x,$v];
}
function dim(&$a,$v) {
    $r1=($a[0]=$v); $r2=($a[0]=val($v)); $r3=($a[0]=$v+2);
    $r4=($a[0]=ref($v)); $r5=($a[0]=7);
    return [$r1,$r2,$r3,$r4,$r5,$a[0],$v];
}
function strings(&$x,$v) {
    $a=($x=$v); $b=($x=val($v)); $c=($x=$v."!");
    $d=($x=ref($v)); $x.="?";return [$a,$b,$c,$d,$x];
}
function compounds(&$x,$v) {
    $a=($x+=$v); $b=($x-=val($v)); $c=($x*=2);
    $d=($x/=2); $e=$x++; $f=++$x; $g=$x--; $h=--$x;
    return [$a,$b,$c,$d,$e,$f,$g,$h,$x];
}
for($j=0;$j<80;$j++) {
    $o=new Cell; $ri=&$o->i; $rf=&$o->f; $rs=&$o->s;
    $a=assign($ri,3); $b=assign($rf,3);
    $ai=[&$o->i]; $af=[&$o->f]; $c=dim($ai,3); $d=dim($af,3);
    $e=strings($rs,"new"); $o->i=10; $o->f=10;
    $f=compounds($ri,3); $g=compounds($rf,3);
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g,$o]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assigned = [3, 3, 5, 3, 7, 7, 3]
    compound = [13, 10, 20, 10, 10, 12, 12, 10, 10]
    assert json.loads(p.stdout) == [assigned, assigned, assigned, assigned,
        ["new", "new", "new!", "new", "new?"], compound, compound,
        {"i": 10, "f": 10, "s": "new?"}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_reference_read_checks_and_indirect_nested_writes(tmp_path, mode):
    code = r'''
class Node { public $p; public function __construct($p) {$this->p=$p;} }
function strlen_ref(&$s) {return strlen($s);}
function count_ref(&$a) {return count($a);}
function checks(&$s,&$a,&$v) {
    $r=[strlen($s),count($a),isset($v),empty($v),$v??"absent"];
    if(isset($v)) $r[]=1; else $r[]=0;
    if(!isset($v)) $r[]=2; else $r[]=3;
    return $r;
}
function nested(&$a,$v) {
    $a[0]->p[0]->p=$v;
    $a[0]->p[0]->p+=2;
    $r=&$a[0]->p[0]->p; $r++;
    return [$a[0]->p[0]->p,isset($a[0]->p[0]->p)];
}
$out=[];
foreach([null,false,3,"x",[1,2]] as $v) {
    for($i=0;$i<80;$i++) {
        $s=str_repeat("a",5);$a=[2,3,4];$sv=&$s;$av=&$a;$vv=&$v;
        $r=checks($sv,$av,$vv);
        $x=[new Node([new Node(1)])];$xr=&$x;$n=nested($xr,4);
        $l=strlen_ref($s);$c=count_ref($a);
    } $out[]=[$r,$n,$l,$c];
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    expected = []
    for v in [None, False, 3, "x", [1, 2]]:
        present = v is not None
        expected.append([[5, 3, present, not bool(v),
            v if present else "absent", 1 if present else 0,
            3 if present else 2], [7, True], 5, 3])
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_string_membership_smart_branches_and_temporary_needles(tmp_path, mode):
    code = r'''
function same($x) {return $x;}
function member(string $s) {
    $bits=0;
    if(in_array($s,["red","green","blue"],true)) $bits|=1;
    if(!in_array($s,["red","green","blue"],true)) $bits|=2;
    if(in_array($s,["red","green","blue"])) $bits|=4;
    if(!in_array($s,["red","green","blue"])) $bits|=8;
    return [$bits,in_array(same($s),["red","green","blue"],true),
            in_array($s."!",["red!","green!","blue!"],true),
            in_array($s,["red","green","blue"],true)];
}
$out=[];
foreach(["red","absent","green","0","blue",""] as $s) {
    for($i=0;$i<100;$i++) $r=member($s);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    yes = [5, True, True, True]
    no = [10, False, False, False]
    assert json.loads(p.stdout) == [yes, no, yes, no, yes, no]
    assert p.stderr == ""
