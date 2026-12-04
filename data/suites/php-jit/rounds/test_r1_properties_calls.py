import json
import os

import pytest

from test_r1_workloads import php_script, OBJECTS


PROPERTIES = r'''
interface I {}
interface J {}
class Base implements I,J {
    public $v; public int $typed=3; public ?int $nullable=null;
    public int $uninitialized; public readonly int $ro;
    protected int $protected=7; private int $private=8;
    public static int $stat=0;
    public function __construct($v) { $this->v=$v; $this->ro=11; }
    public function inner() { return [$this->protected,$this->private,$this->ro]; }
    public function mutate() {
        $a=$this->typed++; $b=++$this->typed;
        $c=$this->typed--; $d=--$this->typed;
        $this->nullable ??= 5;
        return [$a,$b,$c,$d,$this->typed,$this->nullable];
    }
    public static function work() { self::$stat=3; return ++self::$stat; }
}
final class FinalData extends Base {}
class Child extends Base { public static function work() { return parent::work()+2; } }
class Hooked {
    public int $p=2 { get => $this->p; set { $this->p=$value*2; } }
}
function inspect(Base $o) {
    $a=$o->v; $r=&$o->v; $r="changed";
    $t=&$o->typed; $t+=1;
    $props=[isset($o->v),empty($o->v),isset($o->uninitialized),empty($o->uninitialized),
            $o->uninitialized ?? 9,$o->ro,$o->inner(),$o->mutate()];
    $o->v.="!";
    return [$a,$r,$o->typed,$props];
}
function hook(Hooked $h) { $h->p=3; return $h->p; }
function union_arg(int|string $x): int|string { return $x; }
function object_arg(I&J $x): I&J { return $x; }
function object_return($x): Base { return $x; }
function nullable($x): ?int { return $x; }
function float_return($x): float { return $x; }
function &reference_return(&$x): int { return $x; }
function defaults($a=PHP_INT_SIZE,$b=Base::class,$c=[1,2]): array { return [$a,$b,$c]; }
$out=[];
foreach([Base::class,FinalData::class,Child::class] as $class) {
    foreach([3,2.5,"s",[1],null,false] as $v) {
        for($i=0;$i<50;$i++) {
            $o=new $class($v); $r=inspect($o); $h=hook(new Hooked);
            $u=union_arg("x"); $j=object_arg($o); $b=object_return($o);
            $n=nullable(null); $f=float_return(3); $x=2; $z=&reference_return($x); $z=7;
            $def=defaults(); $s=$class::work();
        }
        $out[]=[$r,$h,$u,$j===$o,$b===$o,$n,$f,$x,$def,$s];
    }
}
echo json_encode($out),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1225","1235"])
def test_property_guards_hooks_reference_and_type_checks(tmp_path, mode):
    p=php_script(tmp_path,PROPERTIES,mode)
    assert p.returncode==0,p.stderr
    expected=[]
    for cls in ["Base","FinalData","Child"]:
        for v in [3,2.5,"s",[1],None,False]:
            r=[v,"changed!",4,[True,False,False,True,9,11,[7,8,11],[4,6,6,4,4,5]]]
            expected.append([r,6,"x",True,True,None,3,7,[8,"Base",[1,2]],6 if cls=="Child" else 4])
    assert json.loads(p.stdout)==expected
    assert p.stderr==""


CALLS = r'''
function plus($x,$y=4) { return $x+$y; }
function minus($x,$y=4) { return $x-$y; }
class Invoke { public function __invoke($x,$y=4) { return $x*$y; } }
class Methods {
    public function plus($x,$y=4) { return $x+$y+1; }
    public static function minus($x,$y=4) { return $x-$y-1; }
    public function closure() { return function($x,$y=4) { return $x+$y+2; }; }
    public function __call($name,$args) { return $args[0]+$args[1]+3; }
    public static function __callStatic($name,$args) { return $args[0]+$args[1]+4; }
}
function caller($f,$x,$y) { return $f($x,$y); }
function named($f) { return $f(y:3,x:8); }
function extra($x) { return [$x,func_num_args(),func_get_arg(1),func_get_args()]; }
function recursive($n,$a=0) { return $n==0 ? $a : recursive($n-1,$a+$n); }
function mutual_a($n) { return $n ? mutual_b($n-1)+1 : 0; }
function mutual_b($n) { return $n ? mutual_a($n-1)+1 : 0; }
$m=new Methods;
$funcs=["plus","minus",new Invoke,[$m,"plus"],[Methods::class,"minus"],
        $m->closure(),fn($x,$y)=>$x+$y+5,[$m,"unknown"],[Methods::class,"unknown"]];
$out=[];
foreach($funcs as $f) {
    for($i=0;$i<80;$i++) $r=caller($f,8,3); $out[]=$r;
}
for($i=0;$i<80;$i++) {
    $a=named("plus"); $b=extra(2,3,4); $c=recursive(10); $d=mutual_a(12);
    $v=call_user_func("plus",2,3); $w=call_user_func_array("plus",["y"=>3,"x"=>2]);
}
echo json_encode([$out,$a,$b,$c,$d,$v,$w]),"\n";
'''


@pytest.mark.parametrize("mode,opts", [("function",[]),("tracing",[]),("1215",[]),
    ("1235",[]),("tracing",["opcache.jit_max_polymorphic_calls=1"]),
    ("tracing",["opcache.jit_max_polymorphic_calls=10","opcache.jit_debug=4190214"]),
    ("tracing",["opcache.jit_max_recursive_calls=1","opcache.jit_max_recursive_returns=1"])])
def test_dynamic_closure_trampoline_and_recursive_calls(tmp_path,mode,opts):
    p=php_script(tmp_path,CALLS,mode,opts)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[11,5,24,12,4,13,16,14,15],11,[2,3,3,[2,3,4]],55,12,5,5]


@pytest.mark.parametrize("mode", ["function","tracing","1215"])
def test_observed_function_and_internal_calls(tmp_path,mode):
    p=php_script(tmp_path,OBJECTS,mode,options=["zend_test.observer.enabled=1",
        "zend_test.observer.show_output=0","zend_test.observer.observe_all=1",
        "zend_test.observer.set_vm_interrupt_on_begin=1"])
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
                                  [7,True,6],12,18,8,True,True]
    assert p.stderr==""


@pytest.mark.parametrize("option,message", [
    ("zend_test.replace_zend_execute_ex=1", "third party extensions that override zend_execute_ex()"),
    ("zend_test.observer.show_opcode_in_user_handler=ZEND_ECHO", "third party extensions that setup user opcode handlers")])
def test_jit_rejects_incompatible_execute_hooks(tmp_path,option,message):
    p=php_script(tmp_path,'echo json_encode(opcache_get_status(false)["jit"]["enabled"]),"\\n";',
        options=["zend_test.observer.enabled=1","zend_test.observer.show_output=0",option])
    assert p.returncode==0
    assert p.stdout=="false\n"
    assert p.stderr==f"Warning: JIT is incompatible with {message}. JIT disabled. in Unknown on line 0\n"


@pytest.mark.parametrize("mode", ["function","tracing","1215","1225","1235"])
def test_preloaded_functions(tmp_path,mode):
    preload=tmp_path/"preload.php"
    preload.write_text('''<?php
        function preloaded(int $x): int { $s=0;for($i=0;$i<$x;$i++) $s+=$i;return $s; }
        class Preloaded {public function f($x) {return preloaded($x)+1;}}
    ''')
    options=[f"opcache.preload={preload}"]
    if os.geteuid()==0:
        options.append("opcache.preload_user=root")
    p=php_script(tmp_path,'''$o=new Preloaded;for($i=0;$i<100;$i++) $r=$o->f(10);
        echo $r,"\\n";''',mode,options)
    assert p.returncode==0,p.stderr
    assert p.stdout=="46\n"
    if mode in ["1215","1225"]:
        assert "Preloading is incompatible with first-exec and profile triggered JIT" in p.stderr
    else:
        assert p.stderr==""
