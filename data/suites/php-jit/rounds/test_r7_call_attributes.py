import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1202", "1215", "1105"])
def test_deprecated_and_nodiscard_calls_with_used_and_unused_results(tmp_path, mode):
    code = r'''
#[Deprecated('replacement',since:'9.0')]
function old_value($n) {return $n+1;}
#[NoDiscard('keep this value')]
function required_value($n) {return $n+2;}
#[Deprecated]
#[NoDiscard]
function both_value($n) {return $n+3;}
class Values {
    #[Deprecated] public function old($n) {return $n+4;}
    #[NoDiscard] public static function required($n) {return $n+5;}
}
function direct($o,$n) {
    old_value($n);required_value($n);both_value($n);
    $a=old_value($n);$b=required_value($n);$c=both_value($n);
    $o->old($n);Values::required($n);
    return [$a,$b,$c,$o->old($n),Values::required($n)];
}
function dynamic($f,$n) {$f($n);return $f($n);}
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$o=new Values;
for($i=0;$i<60;$i++) $r=direct($o,3);
$out=[$r];
foreach(['old_value','required_value','both_value',[$o,'old'],['Values','required']] as $f) {
    for($i=0;$i<60;$i++) $r=dynamic($f,3);$out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["error_reporting=32767"])
    assert p.returncode == 0, p.stderr
    message = " should either be used or intentionally ignored by casting it as (void)"
    assert json.loads(p.stdout) == [[[4, 5, 6, 7, 8], 4, 5, 6, 7, 8], {
        "Function old_value() is deprecated since 9.0, replacement": 240,
        "The return value of function required_value()" + message + ", keep this value": 120,
        "Function both_value() is deprecated": 240,
        "The return value of function both_value()" + message: 120,
        "Method Values::old() is deprecated": 240,
        "The return value of method Values::required()" + message: 120,
    }]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1202"])
def test_attribute_warning_exception_does_not_execute_callee(tmp_path, mode):
    code = r'''
$calls=0;
#[NoDiscard] function required_value() {global $calls;++$calls;return 3;}
#[Deprecated] function old_value() {global $calls;++$calls;return 4;}
function work($throw) {
    if($throw) {
        required_value();old_value();return 'bad';
    }
    return [required_value(),old_value()];
}
set_error_handler(function($n,$m) {return true;});
for($i=0;$i<60;$i++) $r=work(false);
set_error_handler(function($n,$m) {throw new ErrorException($m);});
try {work(true);} catch(ErrorException $e) {$message=$e->getMessage();}
echo json_encode([$r,$calls,$message]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["error_reporting=32767"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[3, 4], 120,
        "The return value of function required_value() should either be used or intentionally ignored by casting it as (void)"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1202", "1105"])
def test_self_parent_static_calls_from_bound_and_unbound_scoped_closures(tmp_path, mode):
    code = r'''
class Base {
    public static function value($n) {return [static::class,$n+1];}
    protected static function secret($n) {return $n+2;}
}
class Child extends Base {
    public static function value($n) {return [static::class,$n+3];}
    public function closures($marker) {
        return [function($n) use ($marker) {return [self::value($n),parent::value($n),parent::secret($n)];},
            static function($n) use ($marker) {return [self::value($n),parent::value($n),parent::secret($n)];}];
    }
}
class Grandchild extends Child {}
$out=[];
foreach([new Child,new Grandchild] as $o) {
    foreach($o->closures(1) as $f) {
        for($i=0;$i<70;$i++) $r=$f(4);$out[]=$r;
    }
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[name, 7], [name, 5], 6]
                                  for name in ["Child", "Child", "Grandchild", "Grandchild"]]
    assert p.stderr == ""
