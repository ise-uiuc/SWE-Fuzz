import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1105", "1005", "1202", "1253", "0053", "1254"]


@pytest.mark.parametrize("mode", MODES)
def test_temporary_reference_returns_unwrap_and_assign_to_typed_aliases(tmp_path, mode):
    code = r'''
class Cell {public int $i=0;public float $f=0;public array $a=[];public string $s='';}
function &local($v) {$x=$v;return $x;}
function &existing(&$v) {return $v;}
function wrap($v) {return local($v);}
function wrap_existing(&$v) {return existing($v);}
function assign(&$x,$v) {return ($x=local($v));}
function assign_dim(&$a,$v) {return ($a[0]=local($v));}
function sort_temp($v) {return sort(local($v));}
function dynamic($fn,$v) {return $fn(local($v));}
function first(&$a) {return $a[0];}
function value($a) {return $a[0];}
$out=[];
foreach([3,3.5,'text',[3,2,1],(object)['p'=>4]] as $v) {
    for($k=0;$k<60;$k++) {$a=wrap($v);$b=wrap_existing($v);}
    $out[]=[$a,$b];
}
for($k=0;$k<60;$k++) {
    $o=new Cell;$ri=&$o->i;$rf=&$o->f;$ra=&$o->a;$rs=&$o->s;
    $a=assign($ri,3);$b=assign($rf,4);$c=assign($ra,[3,2,1]);$d=assign($rs,'new');
    $arr=[&$o->i];$e=assign_dim($arr,7);
    $f=sort_temp([3,2,1]);$g=dynamic('first',[5,6]);$h=dynamic('value',[5,6]);
}
echo json_encode([$out,[$a,$b,$c,$d,$e,$f,$g,$h],$o]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0x7FFEBFFF"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[v,v] for v in [3,3.5,'text',[3,2,1],{'p':4}]],
        [3,4,[3,2,1],'new',7,True,5,5],{'i':7,'f':4,'a':[3,2,1],'s':'new'}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_reference_temporaries_as_method_receivers_and_array_iteration_values(tmp_path, mode):
    code = r'''
class Box {public int $p=3;public function value() {return $this->p;}}
function &local($v) {return $v;}
function &alias(&$v) {return $v;}
function call($v) {return local($v)->value();}
function call_alias(&$v) {return alias($v)->value();}
function direct($v) {return local($v)->p;}
function return_dim(&$v) {return $v[0];}
function foreach_ref(&$v) {$out=[];foreach($v as $x) $out[]=$x;return $out;}
function overwrite($v) {$copy=$v;$v=9;return [$copy,$v];}
$out=[];
for($i=0;$i<60;$i++) {
    $o=new Box;$a=call($o);$b=call_alias($o);$c=direct($o);
    $n=7;$arr=[&$n];$d=return_dim($arr);$e=foreach_ref($arr);
    $f=overwrite($arr);$g=overwrite($o);$h=overwrite(str_repeat('a',4));
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g,$h]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [3,3,3,7,[7],[[7],9],[{'p':3},9],['aaaa',9]]
    assert p.stderr == ""
