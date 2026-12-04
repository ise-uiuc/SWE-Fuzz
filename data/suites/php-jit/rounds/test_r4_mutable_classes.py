import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","0053","1253","1105"])
def test_runtime_declared_classes_traits_and_typed_properties(tmp_path,mode):
    code = r'''
interface I {public function value();}
trait T {public function twice() {return $this->value()*2;}}
class P {protected int $p=3;public static int $s=4;}
function register() {
    class Mutable extends P implements I {
        use T;
        public int $i=3;public float $f=3;public array $a=[1,2];public $v=3;
        public function value() {return $this->p+$this->i;}
        public function work($n) {
            $this->i=$n;$this->i+=2; ++$this->i;$this->i--;
            $this->f=$n;$this->f+=0.5;++$this->f;$this->f--;
            $this->v=$n;$this->v*=2;$this->a[0]+=$n;
            self::$s=$n;self::$s+=2;
            return [$this->i,$this->f,$this->v,$this->a,self::$s,$this->twice()];
        }
    }
    class Child extends Mutable {public function value() {return parent::value()+1;}}
}
register();
function outside(Mutable $o,$v) {
    $o->i=$v;$o->i+=2;$o->i++;--$o->i;
    $ref=&$o->i;$ref+=1;
    $o->f+=0.5;$o->a[0]+=2;$r=&$o->a;$r[]=3;
    return [$o->i,$o->f,$o->a,$o->value(),$o->twice()];
}
$out=[];
foreach([Mutable::class,Child::class] as $class) {
    for($i=0;$i<80;$i++) {$o=new $class;$a=$o->work(4);$b=outside($o,5);}
    $out[]=[$a,$b];
}
echo json_encode($out),"\n";
'''
    p=php_script(tmp_path,code,mode)
    assert p.returncode == 0,p.stderr
    assert json.loads(p.stdout) == [
        [[6,4.5,8,[5,2],6,18],[8,5,[7,2,3],11,22]],
        [[6,4.5,8,[5,2],6,20],[8,5,[7,2,3],12,24]]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","0053","1253","1105"])
def test_mutable_internal_closures_and_eval_functions_as_dynamic_call_targets(tmp_path,mode):
    code=r'''
eval('function evaluated($x=2,$y=3) {return $x+$y;}');
$functions=[Closure::fromCallable('strlen'),Closure::fromCallable('abs'),
            Closure::fromCallable('evaluated'),fn($x)=>$x*2];
function invoke($f,$v) {return $f($v);}
function invoke_extra($f,$v) {return $f($v,3,4);}
$out=[];
foreach($functions as $j=>$f) {
    $v=$j==0?'abcd':-4;
    for($i=0;$i<80;$i++) $r=invoke($f,$v);$out[]=$r;
}
for($i=0;$i<80;$i++) {$a=invoke_extra('evaluated',4);$b=invoke_extra($functions[2],4);}
echo json_encode([$out,$a,$b]),"\n";
'''
    p=php_script(tmp_path,code,mode)
    assert p.returncode == 0,p.stderr
    assert json.loads(p.stdout) == [[4,4,-1,-8],7,7]
    assert p.stderr == ""
