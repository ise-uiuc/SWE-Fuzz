import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1105", "1005", "1202", "1252", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_compound_array_append_creates_and_updates_null_slots(tmp_path, mode):
    code = r'''
function appends(array $a,$v) {
    $a[]+=$v;$a[]-=$v;$a[]*=$v;$a[]/=$v;
    $a[]%=$v;$a[]|=$v;$a[]&=$v;$a[]^=$v;
    $a[]<<=$v;$a[]>>=$v;$a[].='tail';return $a;
}
function temp($x) {return $x;}
function indirect($v) {
    $a=['x'=>[]];$a['x'][]+=temp($v);$a['x'][]-=temp($v);
    $a['x'][]*=temp($v);$a['x'][]|=temp($v);$a['x'][].=temp('tail');
    return $a;
}
for($i=0;$i<80;$i++) {$a=appends([],3);$b=indirect(3);}
echo json_encode([$a,$b]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[3,-3,0,0,0,3,0,3,0,0,"tail"],
                                  {"x":[3,-3,0,3,"tail"]}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_assignment_results_sent_directly_from_typed_and_untyped_references(tmp_path, mode):
    code = r'''
class Box {public int $i=1;public float $f=1;public $v=1;}
function sink($x) {return $x;}
function work(&$x,&$y) {
    return [sink($x=$y),sink($x=7),sink($x=$y+2),sink($x=3.5),$x,$y];
}
function integer(&$x,&$y) {
    return [sink($x=$y),sink($x=7),sink($x=$y+2),$x,$y];
}
function floating(&$x,$y) {
    return [sink($x=$y),sink($x=7.0),sink($x=$y+2.0),sink($x=3.5),$x,$y];
}
$out=[];
foreach([3,2.5,'4',null] as $y) {
    for($j=0;$j<80;$j++) {$x=1;$r=work($x,$y);}$out[]=$r;
}
foreach([3,4] as $y) {
    for($j=0;$j<80;$j++) {$o=new Box;$r=integer($o->i,$y);}$out[]=$r;
    for($j=0;$j<80;$j++) {$o=new Box;$r=floating($o->f,$y+0.0);}$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[3,7,5,3.5,3.5,3],[2.5,7,4.5,3.5,3.5,2.5],
        ["4",7,6,3.5,3.5,"4"],[None,7,2,3.5,3.5,None],
        [3,7,5,5,3],[3,7,5,3.5,3.5,3],[4,7,6,6,4],[4,7,6,3.5,3.5,4]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_property_assignment_and_compounds_handle_nonobjects_after_warmup(tmp_path, mode):
    code = r'''
class Box {public $p=10;}
function write($o,$v) {$o->p=$v;return $o->p;}
function add($o,$v) {$o->p+=$v;return $o->p;}
function inc($o) {return ++$o->p;}
function post($o) {return $o->p++;}
function write_unset($set) {if($set) $o=new Box;$o->p=3;return $o->p;}
function add_unset($set) {if($set) $o=new Box;$o->p+=3;return $o->p;}
for($i=0;$i<80;$i++) {
    write(new Box,3);add(new Box,3);inc(new Box);post(new Box);
    write_unset(true);add_unset(true);
}
$out=[];$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {$warnings[]=$m;return true;});
foreach([null,false,1,2.5,'s',[]] as $o) {
    foreach(['write','add','inc','post'] as $f) {
        try {$f($o,3);}catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
    }
}
foreach(['write_unset','add_unset'] as $f) {
    try {$f(false);}catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
}
echo json_encode([$out,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    expected = []
    for typ in ["null","false","int","float","string","array"]:
        expected += [["Error",f'Attempt to assign property "p" on {typ}'],
                     ["Error",f'Attempt to assign property "p" on {typ}'],
                     ["Error","Attempt to increment/decrement property \"p\" on " + typ],
                     ["Error","Attempt to increment/decrement property \"p\" on " + typ]]
    expected += [["Error",'Attempt to assign property "p" on null']]*2
    assert json.loads(p.stdout) == [expected,["Undefined variable $o"]]
    assert p.stderr == ""
