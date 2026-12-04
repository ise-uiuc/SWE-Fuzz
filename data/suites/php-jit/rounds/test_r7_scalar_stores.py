import json
import operator

import pytest

from test_r1_workloads import php_script


CONFIGS = [(m, o) for m in ["function", "tracing", "1253", "0053", "0153", "1254"]
           for o in ["0x7FFEBFFF", "0"]]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_numeric_assignment_results_replace_refcounted_values_and_typed_references(tmp_path, mode, opt):
    code = r'''
class Box {public int $i=1;public float $f=1;}
function assign(&$x,int $seed) {$v=($seed&15)+1;return ($x=$v)+1;}
function floating(&$x,float $seed) {$v=$seed+0.5;return ($x=$v)+1;}
function replace($x,int $seed) {$v=($seed&15)+1;return ($x=$v)+1;}
function replace_float($x,float $seed) {$v=$seed+0.5;return ($x=$v)+1;}
$out=[];
foreach([null,'old',[1,2],(object)['p'=>3]] as $old) {
    for($i=0;$i<60;$i++) {
        $x=$old;$a=assign($x,3);$out_value=$x;
        $y=$old;$b=floating($y,3.0);
        $c=replace($old,3);$d=replace_float($old,3.0);
    }
    $out[]=[$a,$out_value,$b,$y,$c,$d];
}
for($i=0;$i<60;$i++) {$o=new Box;$a=assign($o->i,3);$b=floating($o->f,3.0);}
$out[]=[$a,$o->i,$b,$o->f];
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[5, 4, 4.5, 3.5, 5, 4.5]] * 4 + [[5, 4, 4.5, 3.5]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_scalar_property_and_array_stores_with_computed_numeric_values(tmp_path, mode, opt):
    operations = [("=", lambda x, y: y), ("+=", operator.add), ("-=", operator.sub),
                  ("*=", operator.mul), ("%=", operator.mod), ("|=", operator.or_),
                  ("&=", operator.and_), ("^=", operator.xor),
                  ("<<=", operator.lshift), (">>=", operator.rshift)]
    declarations = ["class Box {public $p=7;}", "class IntBox {public int $p=7;}"]
    calls = ["$out=[];"]
    expected = []
    for j, (op, fn) in enumerate(operations):
        for target, setup, signature, literal in [
            ("$o->p", "$o", "$o", "new Box"),
            ("$o->p", "$o", "Box $o", "new Box"),
            ("$o->p", "$o", "IntBox $o", "new IntBox"),
            ("$o[0]", "$o", "array $o", "[7]"),
        ]:
            name = f"f_{j}_{len(declarations)}"
            declarations.append(f"function {name}({signature},int $seed) {{"
                                f"$v=($seed&15)+1;{target}{op}$v;return {target};}}")
            calls.append(f"for($i=0;$i<60;$i++) $r={name}({literal},2);$out[]=$r;")
            expected.append(fn(7, 3))
    declarations.append("function float_store(Box $o,float $seed) {$v=$seed+0.5;$o->p=$v;return $o->p;}")
    declarations.append("function float_add(Box $o,float $seed) {$v=$seed+0.5;$o->p+=$v;return $o->p;}")
    calls.append("for($i=0;$i<60;$i++) {$a=float_store(new Box,2.0);$b=float_add(new Box,2.0);}$out[]=[$a,$b];")
    expected.append([2.5, 9.5])
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
