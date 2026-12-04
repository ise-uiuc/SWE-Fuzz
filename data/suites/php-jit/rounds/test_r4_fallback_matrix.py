import json

import pytest

from test_r1_workloads import php_script


CONFIGS = [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
           ("1105", "0x7FFEBFFF"), ("1005", "0x7FFEBFFF"),
           ("1202", "0"), ("function", "0"), ("tracing", "0"),
           ("1254", "0"), ("0053", "0"), ("1252", "0")]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_undefined_operands_and_null_arithmetic_fallbacks(tmp_path, mode, opt):
    code = r'''
function missing_left($v) {
    return [$u+$v,$u-$v,$u*$v,$u|$v,$u&$v,$u^$v,$u<<$v,$u>>$v,$u%$v];
}
function missing_right($v) {
    return [$v+$u,$v-$u,$v*$u,$v|$u,$v&$u,$v^$u,$v<<$u,$v>>$u];
}
function missing_inc() {$r=$u++;return [$r,$u];}
function nulls($v) {
    $a=null;$a+=$v;$b=null;$b-=$v;$c=null;$c*=$v;
    return [null+$v,$v+null,null-$v,$v-null,null*$v,$v*null,$a,$b,$c];
}
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {$warnings[$m]=($warnings[$m]??0)+1;return true;});
for($i=0;$i<60;$i++) {$a=missing_left(2);$b=missing_right(2);$c=missing_inc();$d=nulls(2.5);}
echo json_encode([$a,$b,$c,$d,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[2,-2,0,2,0,2,0,0,0],
        [2,2,0,2,0,2,2,2],[None,1],
        [2.5,2.5,-2.5,2.5,0,0,2.5,-2.5,0],
        {"Undefined variable $u": 18*60}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_dynamic_and_empty_property_names_with_used_compound_results(tmp_path, mode, opt):
    code = r'''
#[AllowDynamicProperties] class Box {public $p=10;}
function work($o,$key,$v) {
    $a=($o->$key=$v);$b=($o->$key+=2);$c=($o->$key*=3);
    $d=$o->$key++;$e=++$o->$key;$f=$o->$key--;$g=--$o->$key;
    $h=isset($o->$key);$j=empty($o->$key);$k=$o->$key??99;
    return [$a,$b,$c,$d,$e,$f,$g,$h,$j,$k];
}
function empty_name($o,$v) {
    $a=($o->{''}=$v);$b=($o->{''}+=2);$c=$o->{''}++;
    return [$a,$b,$c,$o->{''},isset($o->{''}),empty($o->{''})];
}
$out=[];
foreach(['p','',2] as $key) {
    for($i=0;$i<60;$i++) {$o=new Box;$r=work($o,$key,4);}$out[]=$r;
}
for($i=0;$i<60;$i++) {$o=new Box;$r=empty_name($o,4);}
echo json_encode([$out,$r]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[4,6,18,18,20,20,18,True,False,18]]*3,
                                  [4,6,6,7,True,False]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", [c for c in CONFIGS if c[0] not in
                                      ("tracing", "1254", "1252")])
def test_single_reference_operands_across_integer_and_float_math(tmp_path, mode, opt):
    code = r'''
function left(&$x,$y) {return [$x+$y,$x-$y,$x*$y];}
function right($x,&$y) {return [$x+$y,$x-$y,$x*$y];}
function driver($x,$y) {
    $xr=&$x;$yr=&$y;
    for($i=0;$i<60;$i++) {$a=left($xr,$y);$b=right($x,$yr);}
    return [$a,$b];
}
$out=[];
foreach([[3,2],[3.5,2],[3,2.5],[3.5,2.5]] as [$x,$y]) {
    $out[]=driver($x,$y);
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode,
                   ["opcache.optimization_level=" + opt, "error_reporting=8191"])
    assert p.returncode == 0, p.stderr
    rows = []
    for x,y in [(3,2),(3.5,2),(3,2.5),(3.5,2.5)]:
        common = [x+y,x-y,x*y]
        rows.append([common,common])
    assert json.loads(p.stdout) == rows
    assert p.stderr == ""
