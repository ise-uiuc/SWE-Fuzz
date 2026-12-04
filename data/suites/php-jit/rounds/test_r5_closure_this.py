import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("1253", "0x7FFEBFFF"),
    ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"), ("1254", "0x7FFEBFFF"),
    ("tracing", "0"), ("1253", "0")])
def test_public_properties_in_closures_bound_without_a_class_scope(tmp_path, mode, opt):
    code = r'''
class Box {public $p=3;public $s='old';public $a=[2];public function value($x) {return $this->p+$x;}}
$ops=[
    function($v) {$this->p=$v;return $this->p;},
    function($v) {$this->p+=$v;return $this->p;},
    function($v) {$this->p-=$v;return $this->p;},
    function($v) {$this->p*=$v;return $this->p;},
    function($v) {$this->p<<=$v;return $this->p;},
    function($v) {$this->p>>=$v;return $this->p;},
    function($v) {$this->p%=$v;return $this->p;},
    function($v) {$this->p|=$v;return $this->p;},
    function($v) {$this->p&=$v;return $this->p;},
    function($v) {$this->p^=$v;return $this->p;},
    function($v) {return [$this->p++,++$this->p,$this->p--,--$this->p];},
    function($v) {$this->s.='!';return $this->s;},
    function($v) {$this->a[0]+=$v;return $this->a;},
    function($v) {return $this->value($v);},
    function($v) {$method='value';return $this->$method($v);},
    function($v) {$property='p';return [$this->$property++,isset($this->$property),$this->$property];},
];
$out=[];
foreach($ops as $op) {
    $o=new Box;$f=Closure::bind($op,$o,null);
    for($i=0;$i<80;$i++) {$o->p=3;$o->s='old';$o->a=[2];$r=$f(2);}
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [2,5,1,6,12,0,1,3,2,1,[3,5,5,3],'old!',[4],5,5,[3,True,4]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "1253", "0053"])
def test_final_class_fetches_and_static_properties_used_as_instance_names(tmp_path, mode):
    code = r'''
final class FinalBox {
    public $p=3;public static $s=4;
    public function read() {return $this->p;}
    public function compound($v) {$this->p+=$v;return $this->p;}
}
class ParentBox {private $p=3;public function read() {return $this->p;}}
class ChildBox extends ParentBox {public $p=4;}
class Reader {public function read(ChildBox $o) {return $o->p;}}
function static_name(FinalBox $o) {return [$o->s??9,isset($o->s),empty($o->s)];}
function private_name(ParentBox $o) {return $o->p??9;}
$out=[];
for($i=0;$i<80;$i++) {
    $o=new FinalBox;$a=$o->read();$b=$o->compound(2);$c=static_name($o);
    $child=new ChildBox;$d=$child->read();$e=(new Reader)->read($child);$f=private_name($child);
}
echo json_encode([$a,$b,$c,$d,$e,$f]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [3,5,[9,False,True],3,4,4]
    assert p.stderr == ""
