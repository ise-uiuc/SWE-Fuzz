import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("0054", []),
    ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
])
def test_coalescing_fetch_guards_with_missing_null_and_changed_slot_types(tmp_path, mode, options):
    code = r'''
class Slot { public $p; public int $typed; }
function temp($a) {return array_merge([],$a);}
function make_key() {return str_repeat("k",1);}
function obj($o) {return $o;}
function cv_array(array $a) {
    $s=0;for($i=0;$i<100;$i++) {$s+=($a["k"]??5)+1;}return $s;
}
function temp_array(array $a) {
    $s=0;for($i=0;$i<100;$i++) {$s+=(temp($a)["k"]??5)+1;}return $s;
}
function temp_key(array $a) {
    $s=0;for($i=0;$i<100;$i++) {$s+=($a[make_key()]??5)+1;}return $s;
}
function both(array $a) {
    $s=0;for($i=0;$i<100;$i++) {$s+=(temp($a)[make_key()]??5)+1;}return $s;
}
function prop(Slot $o) {
    $s=0;for($i=0;$i<100;$i++) {$s+=($o->p??5)+1;}return $s;
}
function typed(Slot $o) {
    $s=0;for($i=0;$i<100;$i++) {$s+=(obj($o)->typed??5)+1;}return $s;
}
$out=[];
foreach([["k"=>3],[],["k"=>null],["k"=>2.5],["k"=>"4"]] as $a) {
    $o=new Slot;
    if(array_key_exists("k",$a)) {$o->p=$a["k"];if($a["k"]!==null) $o->typed=(int)$a["k"];}
    for($j=0;$j<30;$j++) $r=[cv_array($a),temp_array($a),temp_key($a),both($a),prop($o),typed($o)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == [[400]*6, [600]*6, [600]*6,
                                  [350]*5 + [300], [500]*6]
    if not options or "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("options", [[], ["opcache.jit_hot_side_exit=0"],
    ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"],
    ["opcache.jit_debug=4190214"]])
def test_missing_list_element_and_uninitialized_property_repeat_vm_fetch(tmp_path, options):
    code = r'''
class Slot {public $p;public int $typed;}
function read_list(array $a) {
    $s=0;for($i=0;$i<40;$i++) {[$v]=$a;$s+=$v;}return $s;
}
function read_prop(Slot $o) {
    $s=0;for($i=0;$i<40;$i++) {$s+=$o->p;}return $s;
}
function read_typed(Slot $o) {
    $s=0;for($i=0;$i<40;$i++) {$s+=$o->typed;}return $s;
}
$o=new Slot;$o->p=3;$o->typed=4;
for($i=0;$i<20;$i++) {$warm=[read_list([2]),read_prop($o),read_typed($o)];}
$errors=[];
set_error_handler(function($n,$m) use (&$errors) {$errors[]=$m;return true;});
$missing=read_list([]);unset($o->p);$prop=read_prop($o);unset($o->typed);
try {read_typed($o);} catch(Throwable $e) {$exception=[get_class($e),$e->getMessage()];}
echo json_encode([$warm,$missing,$prop,array_count_values($errors),$exception]),"\n";
'''
    p = php_script(tmp_path, code, options=options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == [[80, 120, 160], 0, 0,
        {'Undefined array key 0': 40, 'Undefined property: Slot::$p': 40},
        ["Error", "Typed property Slot::$typed must not be accessed before initialization"]]
    if not options or "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""
