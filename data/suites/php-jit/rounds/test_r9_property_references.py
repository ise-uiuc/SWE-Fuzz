import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0053", "1105", "1215"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_indirect_property_writes_with_runtime_readonly_and_set_visibility(tmp_path, mode, opt):
    code = r'''
class Plain {public $p=[3];}
class ReadOnlyCell {public readonly array $p;public function __construct() {$this->p=[3];}}
class PrivateCell {public private(set) array $p=[3];}
class ProtectedCell {public protected(set) array $p=[3];}
class TypedCell {public ?int $p=null;}
function append($o) {$o->p[]=5;return $o->p;}
function alias($o) {$r=&$o->p;$r[]=5;return $r;}
function element($o) {$r=&$o->p[0];$r+=2;return $o->p;}
function invoke($f,$o) {try {return $f($o);}catch(Throwable $e) {return [get_class($e),$e->getMessage()];}}
$out=[];
foreach(['append','alias','element'] as $f) {
    foreach([Plain::class,ReadOnlyCell::class,PrivateCell::class,ProtectedCell::class,TypedCell::class] as $c) {
        for($i=0;$i<80;$i++) $r=invoke($f,new $c);$out[]=$r;
    }
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    blocked = [
        ["Error", "Cannot indirectly modify readonly property ReadOnlyCell::$p"],
        ["Error", "Cannot indirectly modify private(set) property PrivateCell::$p from global scope"],
        ["Error", "Cannot indirectly modify protected(set) property ProtectedCell::$p from global scope"],
    ]
    promotion = ["TypeError", "Cannot auto-initialize an array inside property TypedCell::$p of type ?int"]
    ref_promotion = ["TypeError", "Cannot auto-initialize an array inside a reference held by property TypedCell::$p of type ?int"]
    assert json.loads(p.stdout) == [[3, 5]] + blocked + [promotion] + [[3, 5]] + blocked + [ref_promotion] + [[5]] + blocked + [promotion]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1252", "1253", "0053", "1105", "1215"])
def test_known_property_metadata_on_reference_and_array_promotion_errors(tmp_path, mode):
    code = r'''
class ReadOnlyCell {public readonly array $p;public function __construct() {$this->p=[3];}
    public function alias() {$r=&$this->p;return $r;}}
class PrivateCell {public private(set) array $p=[3];}
class TypedCell {public ?int $p=3;public ?array $a=null;
    public function promote() {$this->p[]=5;return $this->p;}
    public function allowed() {$this->a[]=5;return $this->a;}}
function readonly_alias(ReadOnlyCell $o) {$r=&$o->p;return $r;}
function private_alias(PrivateCell $o) {$r=&$o->p;return $r;}
function promote(TypedCell $o) {$o->p[]=5;return $o->p;}
function allowed(TypedCell $o) {$o->a[]=5;return $o->a;}
$out=[];
foreach(['readonly_alias','private_alias','promote'] as $f) {
    for($i=0;$i<80;$i++) {
        $o=$f==='readonly_alias'?new ReadOnlyCell:($f==='private_alias'?new PrivateCell:new TypedCell);
        try {$r=$f($o);}catch(Throwable $e) {$r=[get_class($e),$e->getMessage()];}
    }
    $out[]=$r;
}
foreach(['alias','promote','allowed'] as $f) {
    for($i=0;$i<80;$i++) {
        $o=$f==='alias'?new ReadOnlyCell:new TypedCell;
        try {$r=$o->$f();}catch(Throwable $e) {$r=[get_class($e),$e->getMessage()];}
    }
    $out[]=$r;
}
for($i=0;$i<80;$i++) $r=allowed(new TypedCell);$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    ro = ["Error", "Cannot indirectly modify readonly property ReadOnlyCell::$p"]
    private = ["Error", "Cannot indirectly modify private(set) property PrivateCell::$p from global scope"]
    promotion = ["TypeError", "Cannot auto-initialize an array inside property TypedCell::$p of type ?int"]
    scalar = ["Error", "Cannot use a scalar value as an array"]
    assert json.loads(p.stdout) == [ro, private, scalar, ro, scalar, [5], [5]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1252", "1253", "0053", "1105", "1215"])
def test_typed_references_on_conditionally_declared_class_property_tables(tmp_path, mode):
    code = r'''
if (PHP_INT_SIZE===8) {
    class Cell {public int $p=3;public array $a=[4];public float $f=2;}
}
function ref_int(Cell $o) {$r=&$o->p;$r+=2;return [$r,$o->p];}
function ref_float(Cell $o) {$r=&$o->f;$r+=2;return [$r,$o->f];}
function ref_array(Cell $o) {$r=&$o->a;$r[]=5;return [$r,$o->a];}
function generic($o) {$r=&$o->p;$r+=2;return [$r,$o->p];}
for($i=0;$i<80;$i++) {
    $r=[ref_int(new Cell),ref_float(new Cell),ref_array(new Cell),generic(new Cell)];
}
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[5, 5], [4, 4], [[4, 5], [4, 5]], [5, 5]]
    assert p.stderr == ""
