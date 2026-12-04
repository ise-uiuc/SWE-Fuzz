import json

import pytest

from test_r1_workloads import php_script


BUILTINS = r'''
namespace Ns;
class Props {public string $s=" abc ";public array $a=[3,1,2];}
class Hook {public string $s=" abc " {get=>$this->s;}}
function builtins(&$s,&$a,&$n) {
    return [trim($s),ltrim($s),rtrim($s),trim($s," c"),strtoupper($s),strtolower($s),
            substr($s,1,3),strpos($s,"b",1),strstr($s,"b",true),
            strtr($s,"ab","XY"),str_replace("b","B",$s),implode("-",$a),
            min($n,7),max($n,7),clamp($n,3,7),dechex($n),is_numeric($s)];
}
function property_args($o) { $a=strtoupper($o->s);$b=trim($o->s);sort($o->a);return [$a,$b,$o->a]; }
function hook_args($o) { return [trim($o->s),strtoupper($o->s)]; }
function has_constant() { $s=0;if(defined("DYNAMIC_VALUE")) $s++;if(!defined("NO_VALUE")) $s+=2;return $s; }
$before=0;for($i=0;$i<80;$i++) $before=has_constant();
define("DYNAMIC_VALUE",7);
for($i=0;$i<80;$i++) {
    $s=" abc ";$a=["x","y"];$n=11;$r=builtins($s,$a,$n);
    $p=property_args(new Props);$h=hook_args(new Hook);$after=has_constant();
}
echo json_encode([$r,$p,$h,$before,$after]),"\n";
'''


@pytest.mark.parametrize("mode,observe", [("function",False),("tracing",False),
    ("1215",False),("1235",False),("function",True),("tracing",True)])
def test_frameless_builtin_observation_and_namespace_property_arguments(tmp_path,mode,observe):
    options=[]
    if observe:
        options=["zend_test.observer.enabled=1","zend_test.observer.observe_all=1",
                 "zend_test.observer.show_output=0"]
    p=php_script(tmp_path,BUILTINS,mode,options)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[["abc","abc "," abc","ab"," ABC "," abc ",
        "abc",2," a"," XYc "," aBc ","x-y",7,11,7,"b",False],
        [" ABC ","abc",[1,2,3]],["abc"," ABC "],2,3]
    assert p.stderr==""


ARRAY_VARIANTS = r'''
class Access implements ArrayAccess,Countable {
    public array $a=[0=>3,1=>4];
    public function offsetExists(mixed $k): bool {return isset($this->a[$k]);}
    public function offsetGet(mixed $k): mixed {return $this->a[$k]??null;}
    public function offsetSet(mixed $k,mixed $v): void {if($k===null) $this->a[]=$v;else $this->a[$k]=$v;}
    public function offsetUnset(mixed $k): void {unset($this->a[$k]);}
    public function count(): int {return count($this->a);}
}
function reading($a,$key) {return [$a[$key],isset($a[$key]),empty($a[$key]),$a[$key]??9];}
function writing($a,$key) {$a[$key]=8;$a[]=9;unset($a[1]);return [$a[0],count($a),isset($a[1])];}
function list_refs(&$a) { [&$x,&$y]=$a;$x+=2;$y+=3;return $a; }
function foreach_refs(&$a) {foreach($a as &$v) $v+=2;unset($v);return $a;}
function iterator($it) {$s=0;foreach($it as $k=>$v) $s+=$k+$v;return $s;}
$out=[];
foreach([[3,4],new Access,new ArrayObject([3,4]),"34"] as $a) {
    for($i=0;$i<80;$i++) $r=reading($a,0);$out[]=$r;
}
$writes=[];
foreach([[3,4],new Access,new ArrayObject([3,4])] as $initial) {
    for($i=0;$i<80;$i++) {$a=is_object($initial)?clone $initial:$initial;$r=writing($a,0);} $writes[]=$r;
}
for($i=0;$i<80;$i++) {
    $a=[3,4];$refs=list_refs($a);$b=[1,2];$foreach=foreach_refs($b);
    $sum=iterator(new ArrayIterator([3,4]));
}
echo json_encode([$out,$writes,$refs,$foreach,$sum]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1202"])
def test_array_access_objects_string_offsets_and_list_references(tmp_path,mode):
    p=php_script(tmp_path,ARRAY_VARIANTS,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[[3,True,False,3]]*3+[["3",True,False,"3"]],
        [[8,2,False]]*3,[5,7],[3,4],8]
    assert p.stderr==""


LAZY = r'''
class LazyData { public int $x; public string $s; }
function read_lazy($o) {return [$o->x,$o->s,isset($o->x),$o->x??7];}
$rc=new ReflectionClass(LazyData::class);
for($i=0;$i<80;$i++) {$o=new LazyData;$o->x=4;$o->s="ready";$warm=read_lazy($o);}
$calls=0;
$ghost=$rc->newLazyGhost(function($o) use (&$calls) {$calls++;$o->x=4;$o->s="ready";});
$a=read_lazy($ghost);$b=read_lazy($ghost);
$proxy=$rc->newLazyProxy(function() use (&$calls) {$calls++;$o=new LazyData;$o->x=4;$o->s="ready";return $o;});
$c=read_lazy($proxy);$d=read_lazy($proxy);
echo json_encode([$warm,$a,$b,$c,$d,$calls]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215"])
def test_lazy_object_property_guards(tmp_path,mode):
    p=php_script(tmp_path,LAZY,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[4,"ready",True,4]]*5+[2]
    assert p.stderr==""
