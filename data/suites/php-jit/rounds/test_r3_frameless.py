import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "0054"])
def test_frameless_three_argument_calls_with_references_and_undefined_args(tmp_path, mode):
    code = r'''
function refs(&$s,&$start,&$length,&$a,&$b,&$strict) {
    return [substr($s,$start,$length),strtr($s,$a,$b),
        in_array($a,[$s,$a],$strict),strpos($s,$a,$start),
        strstr($s,$a,$strict),str_replace($a,$b,$s)];
}
function undefined($set) {
    if($set) {$s='abc';$start=0;$len=2;}
    return substr($s,$start,$len);
}
function undefined_second($set) {
    if($set) $needle='b';
    return str_replace('a',$needle,'abc');
}
$s='abcabc';$start=1;$len=3;$a='b';$b='X';$strict=true;
for($i=0;$i<80;$i++) {$r=refs($s,$start,$len,$a,$b,$strict);undefined(true);undefined_second(true);}
$errors=[];set_error_handler(function($n,$m) use (&$errors) {$errors[]=$m;return true;});
$cold=undefined(false);$other=undefined_second(false);
echo json_encode([$r,$cold,$other,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [["bca","aXcaXc",True,1,"a","aXcaXc"],"","bc",[
        "Undefined variable $s", "Undefined variable $start", "Undefined variable $len",
        "substr(): Passing null to parameter #1 ($string) of type string is deprecated",
        "substr(): Passing null to parameter #2 ($offset) of type int is deprecated",
        "Undefined variable $needle",
        "str_replace(): Passing null to parameter #2 ($replace) of type array|string is deprecated"]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "0054"])
def test_frameless_temporary_arrays_objects_and_exception_cleanup(tmp_path, mode):
    code = r'''
class Text {public function __toString() {return 'abc';}}
class Bomb {public function __toString() {throw new RuntimeException('convert');}}
function text() {return new Text;}
function bomb() {return new Bomb;}
function needle() {return ['a','b'];}
function replacement() {return ['X','Y'];}
function subject() {return ['abc','bac'];}
function work() {
    return [str_replace(needle(),replacement(),subject()),
        str_replace(needle(),replacement(),text()),
        substr(text(),strlen('a'),strlen('ab')),
        strtr(text(),text(),text()),in_array(text(),[new Text],true)];
}
function fail() {return str_replace(needle(),replacement(),bomb());}
for($i=0;$i<80;$i++) $r=work();
$errors=[];for($i=0;$i<10;$i++) {try {fail();}catch(Throwable $e) {$errors[]=[get_class($e),$e->getMessage()];}}
echo json_encode([$r,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[["XYc","YXc"],"XYc","bc","abc",False],
                                  [["RuntimeException","convert"]]*10]
    assert p.stderr == ""
