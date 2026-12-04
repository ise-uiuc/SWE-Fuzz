import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_temporary_object_destructor_throws_during_property_guard_exit(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {
    public $p;public $explode;
    public function __construct($p,$explode){$this->p=$p;$this->explode=$explode;}
    public function __destruct(){
        $GLOBALS['destroyed']++;
        if($this->explode)throw new RuntimeException('destructor');
    }
}
function read($v,$explode){return (new Box($v,$explode))->p;}
function fallback($v,$explode){return (new Box($v,$explode))->p??'fallback';}
function consume($v,$explode){return strlen((new Box($v,$explode))->p);}
function take($v){return $v;}
function argument($v,$explode){return take((new Box($v,$explode))->p);}
$out=[];$destroyed=0;
foreach(['read','fallback','argument','consume']as $f){
    foreach([['abc',false],['xyz',false],[123,true],['abc',false]] as [$v,$explode]){
        for($i=0;$i<60;$i++)try{$r=$f($v,$explode);}catch(RuntimeException $e){$r=$e->getMessage();}
        $out[]=$r;
    }
}
echo json_encode([$out,$destroyed]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        ["abc", "xyz", "destructor", "abc"] * 3 + [3, 3, "destructor", 3], 960]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_list_and_nested_temporary_reads_repeat_missing_fetches(run_cli, tmp_path, mode, opt):
    code = r'''
function copy_array($a){return $a;}
function copy_object($o){return $o;}
function list_read($a){[$x,$y]=copy_array($a);return [$x,$y];}
function nested($a){return $a[0]['p'];}
function deep($a){return copy_array($a)[0]['p'];}
function obj($o){return copy_object($o)->p;}
function argument($a){return take(copy_array($a)['p']);}
function take($x){return $x;}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
$out=[];
foreach([[2,3],[],[2,3]]as $a){for($i=0;$i<50;$i++)$r=list_read($a);$out[]=$r;}
foreach(['nested','deep']as $f){
    foreach([[['p'=>3]],[[]],[['p'=>3]]]as $a){for($i=0;$i<50;$i++)$r=$f($a);$out[]=$r;}
}
foreach([(object)['p'=>3],(object)[],(object)['p'=>3]]as $o){for($i=0;$i<50;$i++)$r=obj($o);$out[]=$r;}
foreach([['p'=>3],[],['p'=>3]]as $a){for($i=0;$i<50;$i++)$r=argument($a);$out[]=$r;}
echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[2, 3], [None, None], [2, 3]] + [3, None, 3] * 4,
        {"Undefined array key 0": 50, "Undefined array key 1": 50,
         'Undefined array key "p"': 150, "Undefined property: stdClass::$p": 50}]
    assert result.stderr == ""
