import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1215", "1235", "1202", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_namespace_argument_resolution_with_hook_and_plain_properties(tmp_path, mode):
    code = r'''
namespace {
    function take($x) {return $x;}
    function bump(&$x) {$x+=2;return $x;}
    function combine($a,$b,$c) {return [$a,$b,$c];}
}
namespace N {
    class Plain {public int $i=3;public string $s=" ab ";}
    class Hook {
        public int $i=3 { get => $this->i; set {$this->i=$value;} }
        public string $s=" ab " {get=>$this->s;}
    }
    class RefHook {public int $i=3 { &get {return $this->i;} } public string $s=" ab ";}
    function byval($o) {
        $x=2.5;$y=4;
        return combine($x+$y,take($o->i),combine(take($o->s),trim($o->s),$x*$y));
    }
    function byref($o) {return combine(bump($o->i),take($o->i),$o->i);}
    $out=[];
    foreach([new Plain,new Hook,new RefHook] as $o) {
        for($i=0;$i<80;$i++) $r=byval($o);$out[]=$r;
    }
    foreach([Plain::class,RefHook::class] as $class) {
        for($i=0;$i<80;$i++) {$o=new $class;$r=byref($o);} $out[]=$r;
    }
    echo json_encode($out),"\n";
}
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[6.5, 3, [" ab ", "ab", 10]]]*3 + [[5, 5, 5]]*2
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_cross_file_inheritance_traits_bound_this_and_static_calls(tmp_path, mode):
    library = tmp_path / "classes.php"
    library.write_text('''<?php
interface RemoteI {public function value();}
trait RemoteTrait {public function traitValue() {return $this->p+1;}}
class Remote implements RemoteI {
    public int $p=3; protected int $q=4; private int $hidden=5;
    protected static int $sp=6; public static int $s=7;
    public function value() {return $this->p+$this->q+$this->hidden;}
    public function inner() {return [$this->q,$this->hidden,self::$sp];}
    public static function staticValue($n=2) {return self::$s+$n;}
}
''')
    code = r'''
require __DIR__."/classes.php";
class Local extends Remote {
    use RemoteTrait;
    public int $hidden=9;
    public function value() {return parent::value()+$this->hidden;}
    public function staticValues() {
        $r=&parent::$sp; $r=8;
        $a=parent::$sp??0; $b=self::$s??0;
        return [$a,$b,parent::staticValue(),static::staticValue(3)];
    }
}
class LocalChild extends Local {public static function staticValue($n=2) {return $n*2;}}
function same($o) {return $o;}
function invoke(Local $o) {
    $a=$o->value();$b=same($o)->value();$c=$o->staticValue(3);
    $d=same($o)->staticValue(4);$e=$o->traitValue();
    return [$a,$b,$c,$d,$e,$o->inner(),$o->staticValues()];
}
$out=[];
foreach([new Local,new LocalChild] as $o) {
    for($i=0;$i<80;$i++) $r=invoke($o);$out[]=$r;
}
$f=function() {return [$this->p,$this->value(),$this->staticValue(3)];};
$bound=$f->bindTo(new Local,Local::class);
for($i=0;$i<80;$i++) {$a=$bound();$b=$f->call(new LocalChild);}
echo json_encode([$out,$a,$b]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    # Local's first inner() call precedes changing the shared protected static property.
    assert json.loads(p.stdout) == [
        [[21, 21, 10, 11, 4, [4, 5, 8], [8, 7, 9, 10]],
         [21, 21, 6, 8, 4, [4, 5, 8], [8, 7, 9, 6]]],
        [3, 21, 10], [3, 21, 6]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_property_updates_via_references_and_temporary_objects(tmp_path, mode):
    code = r'''
class Box {public $p=3;public float $f=3.5;public array $a=[3];}
function same($o) {return $o;}
function &object_ref(&$o) {return $o;}
function work(&$o,$v) {
    $p=&$o->p; $f=&$o->f; $ar=&$o->a;
    $o->p=$v; $o->p+=2; ++$o->p; $o->p--; $o->p*=2;
    same($o)->p=$v; same($o)->p+=3;
    object_ref($o)->p+=1;
    $o->f=$v; $o->f+=0.5; ++$o->f; $o->f--;
    $ar[0]=$v; $ar[0]+=2;
    return [$p,$f,$ar,$o->p,$o->f,$o->a];
}
for($i=0;$i<80;$i++) {$o=new Box;$r=work($o,4);}
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [8, 4.5, [6], 8, 4.5, [6]]
    assert p.stderr == ""
