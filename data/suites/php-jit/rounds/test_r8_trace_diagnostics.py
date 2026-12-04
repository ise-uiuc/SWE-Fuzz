import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "1253", "0053"])
@pytest.mark.parametrize("debug", [0x40000, 0xC0000])
def test_trace_dump_for_indirect_referenced_operands_and_properties(tmp_path, mode, debug):
    code = r'''
class Box {public $p=3;public $child;public $a=[2];}
function identity($x) {return $x;}
function work(Box $o,$v) {
    $name='o';$other='v';
    $alias=&$$name;$ref=&$$other;
    $x=$$name->p;$y=$$other;
    $$name->p=$$other;
    $$name->child->p+=$$other;
    $$name->a[0]+=$$other;
    $z=identity($$name->p);
    $c=$$name===$alias;
    $d=identity($$other);
    return [$x,$y,$z,$c,$d,$$name->child->p,$$name->a];
}
function missing(Box $o) {return [$o->absent??9,isset($o->absent),$o->p];}
$out=[];
for($i=0;$i<70;$i++) {
    $o=new Box;$o->child=new Box;
    $r=work($o,4);$m=missing($o);
}
echo json_encode([$r,$m]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.jit_debug=" + str(debug),
                   "opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr[-2000:]
    assert json.loads(p.stdout) == [[3, 4, 4, True, 4, 7, [6]], [9, False, 4]]
    assert "RETURN" in p.stderr
    assert "FETCH_OBJ_R" in p.stderr


@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
def test_trace_dump_of_returns_across_generator_and_internal_frames(tmp_path, mode):
    code = r'''
function leaf($n) {return abs($n)+1;}
function middle($n) {return leaf($n)*2;}
function gen($n) {for($i=0;$i<$n;$i++) {yield middle($i);}}
function work($n) {$s=0;foreach(gen($n) as $v) $s+=$v;return $s;}
for($i=0;$i<60;$i++) $r=work(15);
echo $r,"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.jit_debug=786432",
                   "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1",
                   "opcache.jit_hot_return=1"])
    assert p.returncode == 0, p.stderr[-2000:]
    assert p.stdout == "240\n"
    assert "RETURN" in p.stderr
    assert "YIELD" in p.stderr
