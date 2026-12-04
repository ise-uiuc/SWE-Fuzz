import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["0011", "0111", "1011", "1111", "1211", "0012", "0112", "1012", "1112", "1212", "0051", "0151", "1251", "0052", "0152", "1252", "0053", "0153", "tracing"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_vm_fallback_trace_opcodes_and_minimal_function_entries(run_cli, tmp_path, mode, opt):
    code = r'''
function empty_function(){}
function fixed(){return 42;}
function typed(int $a,int $b=5,string $c='xy'){return [$a+$b,$c];}
class Box {
    public $p=3;
    public function __clone(){$this->p++;}
}
class NoConstructor {}
class Constructor {public $p;public function __construct($p=5){$this->p=$p;}}
function objects() {
    $a=new Box;$b=clone $a;$c=new NoConstructor;
    $d=new Constructor;$e=new Constructor(9);
    return [$a->p,$b->p,$c instanceof NoConstructor,$d->p,$e->p];
}
function generator($n){yield 1;yield from [2,3];return $n;}
function iterate() {
    $s=0;$k=0;
    foreach(new ArrayIterator([2,4,6]) as $key=>$v){$s+=$v;$k+=$key;}
    $g=generator(7);$a=iterator_to_array($g,false);
    return [$s,$k,$a,$g->getReturn()];
}
function finally_work($n){try{if($n)throw new RuntimeException('caught');return 2;}catch(RuntimeException $e){return $e->getMessage();}finally{$GLOBALS['finished']++;}}
function matching($x){try{return match($x){1=>10,2=>20};}catch(UnhandledMatchError $e){return 'unmatched';}}
function refs(){ $a=[1,2];$b=&$a[0];$c=&$a[1];$b+=3;$c*=4;unset($b);foreach($a as &$v){$v++;}unset($v);return $a;}
$finished=0;
for($i=0;$i<60;$i++){
    $a=empty_function();$b=fixed();$c=typed(3);$d=typed(3,7,'z');
    $e=objects();$f=iterate();$g=finally_work(0);$h=finally_work(1);
    $j=[matching(1),matching(3)];$k=refs();
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g,$h,$j,$k,$finished]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [None, 42, [8, "xy"], [10, "z"],
        [3, 4, True, 5, 9], [12, 3, [1, 2, 3], 7], 2, "caught", [10, "unmatched"], [5, 9], 120]
    assert result.stderr == ""
