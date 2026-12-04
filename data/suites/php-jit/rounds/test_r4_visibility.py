import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1005", "1105", "1202", "0053", "1253", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_readonly_and_asymmetric_properties_allow_mutating_contained_objects(tmp_path, mode):
    code = r'''
class ReadOnlyBox {
    public readonly object $obj;
    public readonly array $a;
    public function __construct() {$this->obj=(object)['p'=>3];$this->a=[4];}
}
class Guarded {
    public private(set) object $obj;
    public private(set) array $a=[4];
    public private(set) int $p=3;
    public function __construct() {$this->obj=(object)['p'=>3];}
    public function inside() {$this->a[0]+=2;$this->p+=2;return [$this->a,$this->p];}
}
function object_unknown($o) {$o->obj->p+=2;return $o->obj->p;}
function object_readonly(ReadOnlyBox $o) {$o->obj->p+=2;return $o->obj->p;}
function object_guarded(Guarded $o) {$o->obj->p+=2;return $o->obj->p;}
function array_unknown($o) {$o->a[0]+=2;return $o->a;}
function array_readonly(ReadOnlyBox $o) {$o->a[0]+=2;return $o->a;}
function array_guarded(Guarded $o) {$o->a[0]+=2;return $o->a;}
function ref_guarded(Guarded $o) {$r=&$o->p;return $r;}
$out=[];
for($i=0;$i<60;$i++) {
    $a=object_unknown(new ReadOnlyBox);$b=object_unknown(new Guarded);
    $c=object_readonly(new ReadOnlyBox);$d=object_guarded(new Guarded);
    $g=new Guarded;$e=$g->inside();
}
foreach([['array_unknown',new ReadOnlyBox],['array_readonly',new ReadOnlyBox],
         ['array_unknown',new Guarded],['array_guarded',new Guarded],['ref_guarded',new Guarded]] as [$f,$o]) {
    try {$f($o);}catch(Throwable $ex) {$out[]=[get_class($ex),$ex->getMessage()];}
}
echo json_encode([[$a,$b,$c,$d,$e],$out]),"\n";
'''
    p=php_script(tmp_path,code,mode)
    assert p.returncode == 0,p.stderr
    ro=['Error','Cannot indirectly modify readonly property ReadOnlyBox::$a']
    ar=['Error','Cannot indirectly modify private(set) property Guarded::$a from global scope']
    ref=['Error','Cannot indirectly modify private(set) property Guarded::$p from global scope']
    assert json.loads(p.stdout) == [[5,5,5,5,[[6],5]],[ro,ro,ar,ar,ref]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_typed_property_array_promotion_and_reference_creation_paths(tmp_path, mode):
    code = r'''
class Slot {public ?int $p=null;public ?array $a=null;public int $unset;}
function promote(Slot $o) {try {$o->p[0]=3;}catch(Throwable $e) {throw $e;}}
function promote_unknown($o) {$o->p[0]=3;}
function allowed(Slot $o) {$o->a[0]=3;$ref=&$o->a;$ref[]=4;return $o->a;}
function reference(Slot $o) {$ref=&$o->p;$ref=5;return [$ref,$o->p];}
function unset_reference(Slot $o) {$ref=&$o->unset;return $ref;}
for($i=0;$i<80;$i++) {$a=allowed(new Slot);$b=reference(new Slot);}
$out=[];
foreach(['promote','promote_unknown','unset_reference'] as $f) {
    try {$f(new Slot);}catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
}
echo json_encode([$a,$b,$out]),"\n";
'''
    p=php_script(tmp_path,code,mode)
    assert p.returncode == 0,p.stderr
    err=['TypeError','Cannot auto-initialize an array inside property Slot::$p of type ?int']
    assert json.loads(p.stdout) == [[3,4],[5,5],[err,err,
        ['Error','Cannot access uninitialized non-nullable property Slot::$unset by reference']]]
    assert p.stderr == ""
