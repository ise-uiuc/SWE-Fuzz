import json

import pytest

from test_r1_workloads import php_script


DIMENSIONS = r'''
class Holder { public array $data; public function __construct($a) { $this->data=$a; } }
function &get_data($o) { return $o->data; }
function by_ref(&$v) { $v+=2; }
function identity($v) { return $v; }
function access(&$a,$key,$o) {
    $x=$a[$key]; $y=identity($a[$key]); by_ref($a[$key]);
    $pre=++$a[$key]; $post=$a[$key]++; $dec=--$a[$key]; $postdec=$a[$key]--;
    $assignment=($a[$key]=9); $compound=($a[$key]+=2);
    $o->data[$key]+=3; get_data($o)[$key]+=4;
    $copy=$a; $a[$key]=20;
    return [$x,$y,$pre,$post,$dec,$postdec,$assignment,$compound,
            $a[$key],$copy[$key],$o->data[$key],isset($a[$key]),empty($a[$key])];
}
function create(&$a,$key) { $a[$key]=5; $a[]=7; return array_values($a); }
function unpack_values($a) { [$x,$y]=$a; return $x+$y; }
$out=[];
foreach([0,1,-1,100,"k","12","",null,true] as $key) {
    for($i=0;$i<60;$i++) {
        $a=[$key=>3]; $o=new Holder($a); $r=access($a,$key,$o);
    } $out[]=$r;
}
for($i=0;$i<60;$i++) {
    $a=null; $created=create($a,"k"); $a=[]; $packed=create($a,0);
    $unpacked=unpack_values([5,7]);
}
echo json_encode([$out,$created,$packed,$unpacked]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1201"])
def test_dimension_keys_indirect_arrays_and_copy_on_write(tmp_path,mode):
    p=php_script(tmp_path,DIMENSIONS,mode,options=["error_reporting=24575"])
    assert p.returncode==0,p.stderr
    expected=[3,3,6,6,6,6,9,11,20,11,10,True,False]
    assert json.loads(p.stdout)==[[expected]*9,[5,7],[5,7],12]
    assert p.stderr==""


DEOPT = r'''
function read($a,$key) { return $a[$key]; }
function read_temp($a,$key) { return array_merge([],$a)[$key]; }
function read_nullable($a,$key) { return $a[$key] ?? "fallback"; }
function read_property($o) { return $o->p; }
function read_nullable_property($o) { return $o->p ?? "fallback"; }
class Data { public $p; }
$out=[]; $errors=[];
set_error_handler(function($no,$message) use (&$errors) { $errors[]=$message; return true; });
foreach([3,2.5,"str",[1,2],null,false,true] as $value) {
    $a=["key"=>$value]; $o=new Data; $o->p=$value;
    for($i=0;$i<60;$i++) {
        $r=[read($a,"key"),read_temp($a,"key"),read_nullable($a,"key"),
            read_property($o),read_nullable_property($o)];
    } $out[]=$r;
}
$a=[]; $o=new Data; unset($o->p);
$out[]=[read($a,"key"),read_temp($a,"key"),read_nullable($a,"key"),
        read_property($o),read_nullable_property($o)];
echo json_encode([$out,$errors]),"\n";
'''


@pytest.mark.parametrize("options", [[],["opcache.jit_hot_side_exit=0"],
    ["opcache.jit_debug=4190214"],["opcache.jit_max_side_traces=1"]])
def test_type_changes_and_missing_values_deoptimize(tmp_path,options):
    p=php_script(tmp_path,DEOPT,options=options)
    assert p.returncode==0,p.stderr
    expected=[]
    for v in [3,2.5,"str",[1,2],None,False,True]:
        expected.append([v,v,"fallback" if v is None else v,v,
                         "fallback" if v is None else v])
    expected.append([None,None,"fallback",None,"fallback"])
    assert json.loads(p.stdout)==[expected,['Undefined array key "key"',
        'Undefined array key "key"','Undefined property: Data::$p']]
