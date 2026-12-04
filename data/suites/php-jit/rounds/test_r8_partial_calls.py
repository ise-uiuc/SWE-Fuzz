import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1251", "1202", "1215", "1105"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_partial_application_and_pipe_calls_with_user_internal_and_method_targets(tmp_path, mode, opt):
    code = r'''
function add($a,$b) {return $a+$b;}
function collect($a,...$rest) {return [$a,$rest];}
class Box {
    public $base=10;
    public function value($a,$b) {return $this->base+$a+$b;}
    public static function twice($a,$b) {return $a*2+$b;}
    public function factory() {return $this->value(?,3);}
}
function invoke($f,$x) {return $f($x);}
function make($o,$n) {
    $f='add';$method='value';
    return [add(?,3),$f(?,4),$o->value(?,5),$o->$method(?,6),
        Box::twice(?,7),$o->factory(),abs(?),substr(?,1,2),
        add(b:8,a:?),collect(1,...),add($n,?),add(...)] ;
}
$out=[];$o=new Box;
for($i=0;$i<70;$i++) $fs=make($o,2);
foreach($fs as $j=>$f) {
    for($i=0;$i<70;$i++) $r=$j===7?$f('abcd'):($j>=9?$f(4,5):invoke($f,4));
    $out[]=$r;
}
function pipes($x) {
    return [$x |> add(?,3) |> abs(...),
        $x |> (fn($n)=>$n*2), 'abcd' |> substr(?,1,2) |> strtoupper(...)];
}
for($i=0;$i<70;$i++) $r=pipes(4);
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [7, 8, 19, 20, 15, 17, 4, "bc", 12,
                                   [1, [4, 5]], 6, 9, [7, 8, "BC"]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1202"])
def test_partial_reference_capture_survives_caller_frame_and_type_guard(tmp_path, mode):
    code = r'''
function mutate(int &$x,int $n) {$x+=$n;return $x;}
function factory(&$x) {return mutate($x,?);}
function invoke($f,$n) {return $f($n);}
$x=1;$f=factory($x);
for($i=0;$i<70;$i++) $r=invoke($f,2);
$message='';try {invoke($f,[]);}catch(TypeError $e) {$message=$e->getMessage();}
echo json_encode([$r,$x,$message]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [141, 141,
        "{closure:pfa:factory():4}(): Argument #1 ($n) must be of type int, "
        f"array given, called in {tmp_path / 'work.php'} on line 5"]
    assert p.stderr == ""
