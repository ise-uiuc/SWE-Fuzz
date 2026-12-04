import json

import pytest

from test_r1_workloads import php_script


EXTERNAL = r'''
class Obj {public $p=3; public int $typed=3; public $child;}
function same($o) {return $o;}
function increment(&$o,$container) {
    $a=++$o->p; $b=$o->p++; $c=--$o->p; $d=$o->p--;
    ++$o->typed; $o->typed++; --$o->typed; $o->typed--;
    ++$container[0]->p; $container[0]->p++; --$container[0]->p; $container[0]->p--;
    ++$o->child->p; $o->child->p++; --$o->child->p; $o->child->p--;
    ++same($o)->p; same($o)->p++; --same($o)->p; same($o)->p--;
    return [$a,$b,$c,$d,$o->p,$o->typed,$container[0]->p,$o->child->p];
}
function assigning(&$o) {
    $a=($o->p=4); $b=($o->p+=2); $o->p.= "x";
    $name="p"; $o->$name="dynamic";
    return [$a,$b,$o->p];
}
$out=[];
foreach([3,2.5] as $v) {
    for($i=0;$i<80;$i++) {
        $o=new Obj;$o->p=$v;$o->child=new Obj;
        $a=increment($o,[new Obj]); $b=assigning($o);
    } $out[]=[$a,$b];
}
echo json_encode($out),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","0054"])
def test_external_object_increment_and_indirect_fetch(tmp_path,mode):
    p=php_script(tmp_path,EXTERNAL,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[[4,4,4,4,3,3,3,3],[4,6,"dynamic"]],
        [[3.5,3.5,3.5,3.5,2.5,3,3,3],[4,6,"dynamic"]]]
    assert p.stderr==""


SMART = r'''
function checks(&$a,&$key,&$value) {
    $s=0;
    if(isset($a[$key])) $s+=1;
    if(empty($a[$key])) $s+=2;
    if(array_key_exists($key,$a)) $s+=4;
    if(is_int($value)) $s+=8;
    if(is_string($value)) $s+=16;
    if(in_array($value,[1,2,3],true)) $s+=32;
    if($value === false) $s+=64;
    if($value !== null) $s+=128;
    if($value == 2) $s+=256;
    return $s;
}
function object_checks($o) {
    $s=0;if(isset($o->p)) $s++;if(empty($o->p)) $s+=2;
    if($o instanceof \stdClass) $s+=4;return $s;
}
function compare(&$a,&$b) {
    $s=0;if($a==$b) $s+=1;if($a!=$b) $s+=2;
    if($a<$b) $s+=4;if($a<=$b) $s+=8;if($a>$b) $s+=16;if($a>=$b) $s+=32;
    if($a===$b) $s+=64;if($a!==$b) $s+=128;return $s;
}
$out=[];
foreach([2,"2",false,null,0,"",[],[1]] as $v) {
    $a=["k"=>$v]; $k="k"; $o=(object)["p"=>$v];
    for($i=0;$i<80;$i++) $r=[checks($a,$k,$v),object_checks($o)];
    $out[]=$r;
}
$a=[];$k="k";$v=2;$out[]=[checks($a,$k,$v),object_checks(new stdClass)];
$comparisons=[];
foreach([["a","b"],["a","a"],[[1],[2]],[[1],[1]],[[1],[]],
        [2,2.0],[false,null],["2",2]] as [$a,$b]) {
    for($i=0;$i<80;$i++) $r=compare($a,$b);$comparisons[]=$r;
}
echo json_encode([$out,$comparisons]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235"])
def test_smart_branches_on_reference_and_non_numeric_values(tmp_path,mode):
    p=php_script(tmp_path,SMART,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[[429,5],[405,5],[199,7],[6,6],[143,7],
        [151,7],[135,7],[133,5],[426,6]], [142,105,142,105,178,169,169,169]]
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["tracing","0054","0154","function"])
def test_live_values_spills_and_side_exit_reconstruction(tmp_path,mode):
    names=[f"$v{i}" for i in range(48)]
    code=["function pressure($limit) {"]
    for i,name in enumerate(names):
        code.append(f"{name}={i if i<24 else i+0.5};")
    code.append("for($i=0;$i<90;$i++) {")
    for i,name in enumerate(names):
        code.append(f"{name} += {i+1 if i<24 else i+0.5};")
    code.append("if($i >= $limit) {")
    for name in names:
        code.append(f"{name} -= 1;")
    code.append("} } return ["+",".join(names)+"]; }")
    code.append('$out=[];foreach([80,0,89] as $limit) {$out[]=pressure($limit);} echo json_encode($out),"\\n";')
    p=php_script(tmp_path,"\n".join(code),mode,options=["opcache.jit_debug=2097152"])
    assert p.returncode==0,p.stderr[-1000:]
    expected=[]
    for limit in [80,0,89]:
        expected.append([(i if i<24 else i+.5)+90*(i+1 if i<24 else i+.5)-(90-limit)
                         for i in range(48)])
    assert json.loads(p.stdout)==expected
