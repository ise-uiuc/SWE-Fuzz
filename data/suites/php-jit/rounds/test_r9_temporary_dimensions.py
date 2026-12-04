import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_guarded_coalescing_of_temporary_arrays_and_keys(tmp_path, mode, opt):
    code = r'''
function container($a) {return $a;}
function make_key($k) {return (string)$k;}
function read($a,$k) {return container($a)[make_key($k)]??'missing';}
function branch($a,$k) {if(isset(container($a)[make_key($k)])) return 1;return 2;}
function consume($a,$k) {return strlen(container($a)[make_key($k)]??'missing');}
function nested($a,$k) {return container($a)[make_key($k)][make_key('p')]??'missing';}
function destructure($a) {[$x,$y]=container($a);return [$x,$y];}
$out=[];
foreach([['x'=>'abc'],['x'=>null],[],['x'=>[1,2]],['x'=>'xyz']] as $a) {
    for($i=0;$i<80;$i++) {$r=read($a,'x');$b=branch($a,'x');}
    $out[]=[$r,$b];
}
foreach([['x'=>'abc'],[],['x'=>'longer']] as $a) {
    for($i=0;$i<80;$i++) $r=consume($a,'x');$out[]=$r;
}
foreach([['x'=>['p'=>'abc']],['x'=>[]],[]] as $a) {
    for($i=0;$i<80;$i++) $r=nested($a,'x');$out[]=$r;
}
$v='abc';$a=[&$v,[2,3]];
for($i=0;$i<80;$i++) $r=destructure($a);$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        ["abc", 1], ["missing", 2], ["missing", 2], [[1, 2], 1], ["xyz", 1],
        3, 7, 6, "abc", "missing", "missing", ["abc", [2, 3]],
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1251", "1252", "1253", "0053"])
def test_temporary_offset_objects_and_object_keys_have_observable_lifetimes(tmp_path, mode):
    code = r'''
class Key {public $name='x';public function __destruct() {$GLOBALS['keys']++;}}
class Offsets implements ArrayAccess {
    public function __destruct() {$GLOBALS['boxes']++;}
    public function offsetGet(mixed $k): mixed {return $k->name==='x'?'abc':null;}
    public function offsetExists(mixed $k): bool {return $k->name==='x';}
    public function offsetSet(mixed $k,mixed $v): void {}
    public function offsetUnset(mixed $k): void {}
}
function read() {return (new Offsets)[new Key];}
function coalesce() {return (new Offsets)[new Key]??'missing';}
function check() {return isset((new Offsets)[new Key]);}
function branch() {if(isset((new Offsets)[new Key]))return 1;return 2;}
$keys=0;$boxes=0;
for($i=0;$i<80;$i++) {$a=read();$b=coalesce();$c=check();$d=branch();}
echo json_encode([$a,$b,$c,$d,$keys,$boxes]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ["abc", "abc", True, 1, 320, 320]
    assert p.stderr == ""
