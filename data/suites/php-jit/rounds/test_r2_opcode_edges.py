import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1215", "1235", "1201", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_dynamic_zero_argument_constructors_and_constructor_skips(tmp_path, mode):
    code = r'''
class Without {public int $p=2;}
class With {public int $p;public function __construct() {$this->p=3;}}
class Defaults {public int $p;public function __construct(int $p=4) {$this->p=$p;}}
class Throwing {public function __construct() {throw new RuntimeException("ctor");}}
function make($class) {return new $class;}
function consume($class) {$o=make($class);return [$o->p,get_class($o)];}
$out=[];
foreach([Without::class,With::class,Defaults::class] as $class) {
    for($i=0;$i<80;$i++) $r=consume($class);$out[]=$r;
}
try {make(Throwing::class);} catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[2, "Without"], [3, "With"], [4, "Defaults"],
                                  ["RuntimeException", "ctor"]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_undefined_cv_warnings_across_boolean_math_and_comparison_opcodes(tmp_path, mode):
    code = r'''
function use_undefined($set) {
    if($set) $x=3;
    return [!$x,(bool)$x,$x===null,$x==null,is_int($x),isset($x),$x??9,
            $x+2,$x<<1,$x."!"];
}
for($i=0;$i<80;$i++) $warm=use_undefined(true);
$messages=[];
set_error_handler(function($n,$m) use (&$messages) {$messages[]=$m;return true;});
$cold=use_undefined(false);
echo json_encode([$warm,$cold,array_count_values($messages)]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[False, True, False, False, True, True, 3, 5, 6, "3!"],
        [True, False, True, True, False, False, 9, 2, 0, "!"],
        {"Undefined variable $x": 8}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_rope_interpolation_of_properties_and_array_values(tmp_path, mode):
    code = r'''
class Text {public string $s="ab";}
function build(Text $o,array $a,string $tail) {
    $x="{$o->s}:{$a['k']}:{$tail}!";
    $y="[{$a[0]}]-{$o->s}";
    return [$x,$y,strlen($x)];
}
for($i=0;$i<80;$i++) {$o=new Text;$r=build($o,["k"=>"cd",0=>"ef"],"gh");}
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ["ab:cd:gh!", "[ef]-ab", 9]
    assert p.stderr == ""
