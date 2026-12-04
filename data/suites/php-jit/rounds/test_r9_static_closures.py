import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0053", "1105", "1202"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_scoped_closures_use_self_and_parent_static_calls_with_and_without_this(tmp_path, mode, opt):
    code = r'''
class Base {
    public static function value($n) {return [static::class,$n+1];}
    protected static function hidden($n) {return [static::class,$n+2];}
}
class Child extends Base {
    public function bound() {return function($n) {return [self::value($n),parent::value($n),self::hidden($n)];};}
    public static function unbound() {return function($n) {return [self::value($n),parent::value($n),self::hidden($n)];};}
    public static function fixed() {return static function($n) {return [self::value($n),parent::value($n),self::hidden($n)];};}
}
class Last extends Child {}
function invoke($f,$n) {return $f($n);}
$out=[];
foreach([new Child,new Last] as $o) {
    foreach([$o->bound(),$o::unbound(),$o::fixed()] as $f) {
        for($i=0;$i<80;$i++) $r=invoke($f,3);$out[]=$r;
    }
}
$f=Closure::bind((new Child)->bound(),null,Child::class);
for($i=0;$i<80;$i++) $r=invoke($f,3);$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    child = [["Child", 4], ["Child", 4], ["Child", 5]]
    last = [["Last", 4], ["Last", 4], ["Last", 5]]
    assert json.loads(p.stdout) == [child] * 3 + [last] * 2 + [child] * 2
    assert p.stderr == ""
