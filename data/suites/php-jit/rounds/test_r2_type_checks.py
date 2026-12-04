import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1252", "0054"])
def test_class_union_intersection_dnf_argument_and_return_guards(tmp_path, mode):
    code = r'''
interface I {} interface J {} interface K {}
class A implements I,J {} class B implements K {}
function named($x): stdClass {return $x;}
function either($x): stdClass|ArrayIterator {return $x;}
function traverse($x): Traversable {return $x;}
function dnf($x): (I&J)|K {return $x;}
function scalar($x): int|float|null {return $x;}
function arg_named(stdClass $x): bool {return true;}
function arg_either(stdClass|ArrayIterator $x): bool {return true;}
function arg_traverse(Traversable $x): bool {return true;}
function arg_dnf((I&J)|K $x): bool {return true;}
function refs(?int &$a=null,float &$b=2.5) {return [$a,$b];}
function pass_named($x) {return named($x);}
function pass_either($x) {return either($x);}
function pass_traverse($x) {return traverse($x);}
function pass_dnf($x) {return dnf($x);}
function calls($o,$it,$a) {
    return [pass_named($o)===$o,pass_either($it)===$it,pass_traverse($it)===$it,
            pass_dnf($a)===$a,arg_named($o),arg_either($it),arg_traverse($it),arg_dnf($a)];
}
$o=new stdClass;$it=new ArrayIterator([1]);$out=[];
foreach([new A,new B] as $a) {
    for($i=0;$i<80;$i++) $r=calls($o,$it,$a);$out[]=$r;
}
for($i=0;$i<80;$i++) {$n=null;$f=3.5;$r=refs($n,$f);$defaults=refs();}
$scalars=[];foreach([3,2.5,null,"4"] as $v) {
    for($i=0;$i<80;$i++) $x=scalar($v);$scalars[]=$x;
}
$errors=[];
foreach([["named",[]],["either",3],["traverse",new stdClass],["dnf",new stdClass],
         ["scalar",[]]] as [$fn,$bad]) {
    try {$fn($bad);} catch(Throwable $e) {$errors[]=[get_class($e),$e->getMessage()];}
}
$arg_errors=[];
foreach([["arg_named",[]],["arg_either",3],["arg_traverse",new stdClass],
         ["arg_dnf",new stdClass]] as [$fn,$bad]) {
    try {$fn($bad);} catch(Throwable $e) {$arg_errors[]=get_class($e);}
}
echo json_encode([$out,$r,$defaults,$scalars,$errors,$arg_errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[ [True]*8 ]*2, [None, 3.5], [None, 2.5], [3, 2.5, None, 4],
        [["TypeError", "named(): Return value must be of type stdClass, array returned"],
         ["TypeError", "either(): Return value must be of type stdClass|ArrayIterator, int returned"],
         ["TypeError", "traverse(): Return value must be of type Traversable, stdClass returned"],
         ["TypeError", "dnf(): Return value must be of type (I&J)|K, stdClass returned"],
         ["TypeError", "scalar(): Return value must be of type int|float|null, array returned"]],
        ["TypeError"]*4]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1202"])
def test_strict_receive_weak_receive_and_typed_reference_coercion(tmp_path, mode):
    strict = tmp_path / "strict.php"
    strict.write_text('''<?php declare(strict_types=1);
function need_float(float $x): float {return $x;}
function need_int(int $x): int {return $x;}
function strict_calls($x) {
    $out=[];
    foreach(["need_int","need_float"] as $f) {
        try {$out[]=$f($x);} catch(TypeError $e) {$out[]="TypeError";}
    } return $out;
}
function strict_return($x): float {return $x;}
''')
    code = r'''
require __DIR__."/strict.php";
class Typed {public int $i=1;public float $f=2.0;}
function typed_refs(int &$a,float &$b) {$a=3;$b=4;return [$a,$b];}
$out=[];
foreach([3,3.5,"4",null] as $x) {
    for($i=0;$i<80;$i++) $r=strict_calls($x);$out[]=$r;
}
for($i=0;$i<80;$i++) {
    $a=need_int("5");$b=need_float("2.5");
    $o=new Typed;$r=typed_refs($o->i,$o->f);$c=strict_return(3);
}
try {strict_return("3");} catch(Throwable $e) {$error=[get_class($e),$e->getMessage()];}
echo json_encode([$out,$a,$b,$r,$o,$c,$error]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[3, 3], ["TypeError", 3.5],
        ["TypeError", "TypeError"], ["TypeError", "TypeError"]],
        5, 2.5, [3, 4], {"i": 3, "f": 4}, 3,
        ["TypeError", "strict_return(): Return value must be of type float, string returned"]]
    assert p.stderr == ""
