import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("function", "0"), ("tracing", "0"),
    ("1253", "0"), ("0053", "0"), ("0153", "0"), ("1254", "0"),
    ("1202", "0"), ("function", "0x10"), ("tracing", "0x10")])
def test_literal_count_and_empty_foreach_without_constant_folding(tmp_path, mode, opt):
    code = r'''
function counts() {return [count([]),count([1]),count([1,2,3]),
    count(['a'=>1,'b'=>2]),sizeof([]),sizeof([1,2])];}
function empty_loop() {$s=10;foreach([] as $k=>$v) $s+=$k+$v;return $s;}
function lengths() {$s='abcd';$t='';return [strlen($s),strlen($t)];}
for($i=0;$i<60;$i++) {$r=counts();$e=empty_loop();$l=lengths();}
echo json_encode([$r,$e,$l]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[0,1,3,2,0,2],10,[4,0]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254"])
def test_chained_property_and_array_arguments_preserve_reference_ownership(tmp_path, mode):
    code = r'''
namespace Chain;
class Leaf {public $p=7;public array $a=[9];}
class Root {public function __construct(public $p,public array $a) {}}
function val($x) {return $x;}
function ref(&$x) {return $x;}
function work($root,$array,$f) {
    return [val($root->p->p),val($array[0]->p),val($root->a[0]),
        $f($array[0]->a[0]),$f($root->p->a[0]),$f($root->a[1]->p),
        isset($array[1][0]),empty($array[1][1]),
        $array[1][0]??11,$root->p->a[0]??12];
}
$leaf=new Leaf;$root=new Root($leaf,[5,$leaf]);$array=[$leaf,[3,0]];
$out=[];
foreach([__NAMESPACE__.'\\val',__NAMESPACE__.'\\ref'] as $f) {
    for($i=0;$i<80;$i++) $r=work($root,$array,$f);$out[]=$r;
}
echo json_encode([$out,$leaf->p,$leaf->a,$root->a[0]]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[7,7,5,9,9,7,True,True,3,9]]*2,7,[9],5]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1202"])
def test_undefined_type_checks_with_used_and_branch_results(tmp_path, mode):
    code = r'''
function used() {return [is_null($missing),is_int($missing),is_bool($missing),
    is_string($missing),is_scalar($missing)];}
function branches() {
    $s=0;if(is_null($missing)) $s+=1;if(!is_null($missing)) $s+=2;
    if(is_int($missing)) $s+=4;if(!is_int($missing)) $s+=8;
    if(is_scalar($missing)) $s+=16;if(!is_scalar($missing)) $s+=32;
    return $s;
}
$warnings=[];set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
for($i=0;$i<60;$i++) {$r=used();$b=branches();}
echo json_encode([$r,$b,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[True,False,False,False,False],41,
                                  {"Undefined variable $missing": 660}]
    assert p.stderr == ""
