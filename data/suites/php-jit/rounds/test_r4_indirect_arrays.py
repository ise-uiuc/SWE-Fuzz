import json
import math
import operator

import pytest

from test_r1_workloads import php_script


CONFIGS = [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
           ("1105", "0x7FFEBFFF"), ("1005", "0x7FFEBFFF"),
           ("0054", "0x7FFEBFFF"), ("1252", "0x7FFEBFFF"),
           ("function", "0"), ("tracing", "0"), ("1253", "0")]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_nested_null_arrays_and_reference_containers_for_every_compound(tmp_path, mode, opt):
    operations = [("+", operator.add), ("-", operator.sub), ("*", operator.mul),
                  ("/", operator.truediv), ("%", lambda x,y: x-math.trunc(x/y)*y),
                  ("|", operator.or_), ("&", operator.and_), ("^", operator.xor),
                  ("<<", operator.lshift), (">>", operator.rshift), ("**", operator.pow)]
    code = ["class Box {public $a;} function id($v) {return $v;}"]
    calls = []
    expected = []
    for i,(op,fn) in enumerate(operations):
        for j,(container,read,setup) in enumerate([
            ("$o->a", "$o->a", "$o=new Box;$o->a=null;"),
            ("$a[0]", "$a[0]", "$a=[null];"),
            ("$$name", "$$name", "$name='a';$a=null;"),
            ("$o->a", "$o->a", "$o=new Box;$o->a=null;$ref=&$o->a;"),
            ("$a[0]", "$a[0]", "$a=[null];$ref=&$a[0];"),
        ]):
            name = f"f{i}_{j}"
            # The first write creates an array from null, then the existing slot is updated.
            code.append(f'''function {name}($key,$v) {{
                {setup}
                {container}[$key] {op}= $v;
                $a1={read}[$key];
                {container}[$key] {op}= id($v);
                return [$a1,{read}[$key],count({read})];
            }}''')
            calls.append(name)
            first=fn(0,2)
            expected.append([first,fn(first,2),1])
    code.append("$out=[];$warnings=[];set_error_handler(function($n,$m) use (&$warnings) {"
                "$warnings[$m]=($warnings[$m]??0)+1;return true;});")
    for name in calls:
        code.append(f"for($i=0;$i<40;$i++) $r={name}('key',2);$out[]=$r;")
    code.append('echo json_encode([$out,$warnings]),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [expected,{'Undefined array key "key"':len(calls)*40}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_assignment_results_from_indirect_arrays_and_typed_element_references(tmp_path, mode, opt):
    code = r'''
class Box {public $a;public int $i=1;public float $f=1;public string $s='old';}
function id($v) {return $v;}
function nested($v) {
    $o=new Box;$o->a=null;
    $a=($o->a[]=id($v));$b=($o->a['key']=$v);$c=($o->a['key']=id($v));
    $d=[null];$e=($d[0][]=$v);$f=($d[0]['key']=id($v));
    return [$a,$b,$c,$e,$f,$o->a,$d];
}
function typed($v,$text) {
    $o=new Box;$a=[&$o->i,&$o->f,&$o->s];
    $r1=($a[0]=$v);$r2=($a[1]=$v);$r3=($a[2]=$text);
    $a[0]+=2;$a[1]+=0.5;$a[2].='!';
    return [$r1,$r2,$r3,$a,$o->i,$o->f,$o->s];
}
$out=[];
foreach([3,2.5,'s',[1,2],null,false,true] as $v) {
    for($i=0;$i<60;$i++) $r=nested($v);$out[]=$r;
}
for($i=0;$i<60;$i++) $t=typed(3,'new');
echo json_encode([$out,$t]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    rows = [[v,v,v,v,v,{"0":v,"key":v},[{"0":v,"key":v}]]
            for v in [3,2.5,'s',[1,2],None,False,True]]
    assert json.loads(p.stdout) == [rows,[3,3,'new',[5,3.5,'new!'],5,3.5,'new!']]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_same_array_assignment_and_compound_union_keep_original_values(tmp_path, mode, opt):
    code = r'''
function self_assign($a) {$a['self']=$a;return $a;}
function self_union($a) {$a['self']+=$a;return $a;}
function append_self($a) {$a[]=$a;return $a;}
function indirect($a) {$o=(object)['a'=>$a];$o->a['self']=$o->a;return $o->a;}
for($i=0;$i<80;$i++) {
    $a=self_assign(['x'=>2]);$b=self_union(['self'=>['z'=>3],'x'=>2]);
    $c=append_self([1,2]);$d=indirect(['x'=>2]);
}
echo json_encode([$a,$b,$c,$d]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [{'x':2,'self':{'x':2}},
        {'self':{'z':3,'self':{'z':3},'x':2},'x':2},[1,2,[1,2]],{'x':2,'self':{'x':2}}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_numeric_hash_and_packed_guards_on_writes_and_reference_fetches(tmp_path, mode, opt):
    code=r'''
function bump(&$v) {$v+=1;}
function constant_key(array $a,$v) {
    for($i=0;$i<20;$i++) {$a[0]+=$v;bump($a[0]);$a[0]=$a[0]+1;}
    return $a;
}
function variable_key(array $a,int $key,$v) {
    for($i=0;$i<20;$i++) {$a[$key]+=$v;bump($a[$key]);$a[$key]=$a[$key]+1;}
    return $a;
}
function write_ref(array &$a,int $key,$v) {
    for($i=0;$i<20;$i++) {$a[$key]=$v+$i;}
    return $a;
}
$out=[];
foreach([[0=>3,'s'=>9],[3,9],[0=>3,100=>9],[0=>3,-1=>9]] as $a) {
    for($j=0;$j<30;$j++) {$r=constant_key($a,2);$s=variable_key($a,0,2);}
    $out[]=[$r,$s];
    $b=$a;$rr=&$b;for($j=0;$j<30;$j++) $t=write_ref($rr,0,2);$out[]=$t;
}
echo json_encode($out),"\n";
'''
    p=php_script(tmp_path,code,mode,["opcache.optimization_level="+opt])
    assert p.returncode == 0,p.stderr
    expected=[]
    for other in ['s',None,'100','-1']:
        if other is None:
            changed=[83,9];assigned=[21,9]
        else:
            changed={'0':83,other:9};assigned={'0':21,other:9}
        expected += [[changed,changed],assigned]
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_appended_reference_and_nested_append_fetches(tmp_path, mode, opt):
    code=r'''
class Box {public $a=null;}
function append_refs($a,$v) {
    $ref=&$a[];$ref=$v;$ref+=2;
    $a[][0]=$v;$a[][1]=$v+1;
    return $a;
}
function prop_appends($o,$v) {
    $ref=&$o->a[];$ref=$v;$ref+=2;
    $o->a[][0]=$v;$o->a[][1]=$v+1;
    return $o->a;
}
function max_ref($a) {$r=&$a[];$r=2;return $a;}
$out=[];
foreach([null,[],[1],['k'=>1]] as $a) {
    for($i=0;$i<60;$i++) {$r=append_refs($a,3);$o=new Box;$o->a=$a;$s=prop_appends($o,3);}
    $out[]=[$r,$s];
}
try {max_ref([PHP_INT_MAX=>1]);}catch(Throwable $e) {$err=[get_class($e),$e->getMessage()];}
echo json_encode([$out,$err]),"\n";
'''
    p=php_script(tmp_path,code,mode,["opcache.optimization_level="+opt])
    assert p.returncode == 0,p.stderr
    a=[5,[3],{'1':4}]
    b=[1,5,[3],{'1':4}]
    c={'k':1,'0':5,'1':[3],'2':{'1':4}}
    assert json.loads(p.stdout) == [[[a,a],[a,a],[b,b],[c,c]],
        ['Error','Cannot add element to the array as the next element is already occupied']]
    assert p.stderr == ""
