import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1201", "1202", "1215", "0054"])
def test_variable_variable_fetch_modes_and_reference_assignment_opcodes(tmp_path, mode):
    code = r'''
class Box {public $p=1;public static $s=2;}
function bump(&$x) {$x+=2;return $x;}
function val($x) {return $x;}
function f($name,$n) {
    $$name=$n;$r=[];
    $r[]=isset($$name);$r[]=empty($$name);$r[]=$$name??5;
    $r[]=val($$name);$r[]=bump($$name);$$name+=3;
    $alias=&$$name;$o=new Box;$o->p=&$alias;Box::$s=&$alias;
    $o->p+=1;Box::$s+=2;$r[]=[$$name,$o->p,Box::$s];
    unset($$name);$r[]=isset($$name);$r[]=empty($$name);$r[]=$$name??5;
    return $r;
}
function list_refs($a) {[$x,&$y]=$a;$y+=3;return [$x,$y,$a];}
function variable_property($o,$name) {
    $r=isset($o->$name);$x=$o->$name;$o->$name+=2;
    $v=&$o->$name;$v+=3;unset($o->$name);return [$r,$x,$v,isset($o->$name)];
}
for($i=0;$i<80;$i++) {$a=f('x',4);$b=list_refs([1,2]);$o=new Box;$c=variable_property($o,'p');}
echo json_encode([$a,$b,$c]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[True,False,4,4,6,[12,12,12],False,True,5],
                                  [1,5,[1,5]],[True,1,6,False]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1201", "1202", "1215", "0054"])
def test_class_fetch_constants_cloning_and_array_unpacking(tmp_path, mode):
    code = r'''
class Base {
    const C=3;public $p=2;public static $s=4;
    public function work($c) {
        $o=clone $this;$o->p+=1;
        $r=[self::C,static::C,$c::C,get_called_class(),$this::class,get_class($o),$o->p];
        $r[]=[isset(self::$s),empty(self::$s),self::$s??5];
        return $r;
    }
}
class Child extends Base {const C=7;}
function merge_unpack($a,$b) {return [...$a,...$b,'x'=>3];}
function cast($v) {return [(array)$v,(object)$v];}
function iterator($a) {$r=[];foreach(new ArrayIterator($a) as $k=>$v) $r[]=[$k,$v];return $r;}
$out=[];
foreach([new Base,new Child] as $o) {
    for($i=0;$i<80;$i++) $r=$o->work(Child::class);$out[]=$r;
}
for($i=0;$i<80;$i++) {
    $a=merge_unpack([1,'x'=>1],['x'=>2,2]);$b=cast([1,'x'=>2]);$c=iterator(['x'=>3,5=>4]);
}
echo json_encode([$out,$a,$b,$c]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[3,3,7,"Base","Base","Base",3,[True,False,4]],
         [3,7,7,"Child","Child","Child",3,[True,False,4]]],
        {"0":1,"x":3,"1":2},[{"0":1,"x":2},{"0":1,"x":2}],[["x",3],[5,4]]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1201", "1202", "1215", "1235"])
def test_large_function_local_cleanup_and_unused_extra_arguments(tmp_path, mode):
    count = 112
    code = [r'''
class Box {
    public static int $dead=0;public function __construct(public int $v) {}
    public function __destruct() {self::$dead++;}
}
function f($x) {
''']
    for i in range(count):
        code.append(f"$v{i}=new Box($x+{i});")
    code.append("return " + "+".join(f"$v{i}->v" for i in range(count)) + ";}")
    code.append(r'''
function extra($x) {return $x+func_num_args();}
function use_extra($x) {return extra($x,new Box(2),[new Box(3)],str_repeat('x',3));}
$sum=0;for($i=0;$i<30;$i++) {$sum+=f(2);$r=use_extra(3);}
echo json_encode([$sum,$r,Box::$dead]),"\n";
''')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [193200,7,3420]
    assert p.stderr == ""
