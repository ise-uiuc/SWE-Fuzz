import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1202", "0053", "1253", "1254", "1105"]


@pytest.mark.parametrize("mode", MODES)
def test_known_properties_compound_ops_with_typed_aliases_and_runtime_ssa(tmp_path, mode):
    # Aliasing the untyped property to an int property also gives it a typed reference.
    cases = [("+=", 5), ("-=", 1), ("*=", 6), ("%=", 1),
             ("|=", 3), ("&=", 2), ("^=", 1), ("<<=", 12), (">>=", 0)]
    code = ["class Anchor {public int $i=3;}", "class Box {public $p=3;"]
    for j, (op, _) in enumerate(cases):
        code.append(f"public function m{j}($v) {{try {{$this->p {op} ($v+0); return $this->p;}} catch(Throwable $e) {{throw $e;}}}}")
    code.append("}")
    for j, (op, _) in enumerate(cases):
        code.append(f"function f{j}(Box $o,$v) {{$o->p {op} ($v+0); return $o->p;}}")
        code.append(f"function g{j}($o,$v) {{try {{$o->p {op} ($v+0); return $o->p;}} catch(Throwable $e) {{throw $e;}}}}")
    code.append("$out=[];")
    for j, _ in enumerate(cases):
        for alias in [False, True]:
            setup = "$anchor=new Anchor;$o->p=&$anchor->i;" if alias else ""
            for call in [f"f{j}($o,2)", f"g{j}($o,2)", f"$o->m{j}(2)"]:
                code.append(f"for($i=0;$i<80;$i++) {{$o=new Box;{setup}$v={call};}} $out[]=$v;")
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [value for _, value in cases for _ in range(6)]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_switch_loop_guards_without_function_ssa_and_with_live_values(tmp_path, mode):
    code = r'''
function switches($values) {
    try {
        $total=0;$out=[];
        foreach($values as $v) {
            switch($v) {
                case -8: case 0: $a=10;break;
                case 1: case 2: $a=20;break;
                case 8: $a=30;break;
                default:$a=40;
            }
            switch($v) {
                case 'a':case 'b':$b=1;break;
                case 'c':case 'd':$b=2;break;
                case 'e':$b=3;break;
                default:$b=4;
            }
            $c=match($v) {0,1=>5,2,8=>6,'a','b'=>7,'e'=>8,default=>9};
            $total += $a+$b+$c;$out[]=[$a,$b,$c];
        }
        return [$total,$out];
    } catch(Throwable $e) {throw $e;}
}
$out=[];
foreach([[0,1,2,8,-8,9],['a','b','c','d','e','z'],[true,false,null,[],2.0]] as $a) {
    for($i=0;$i<80;$i++) $r=switches($a);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [194, [[10,4,5],[20,4,5],[20,4,6],[30,4,6],[10,4,9],[40,4,9]]],
        [302, [[40,1,7],[40,1,7],[40,2,9],[40,2,9],[40,3,8],[40,4,9]]],
        [152, [[10,1,9],[10,4,9],[10,4,9],[40,4,9],[20,4,9]]]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_trace_guards_on_uninitialized_lazy_and_missing_properties(tmp_path, mode):
    code = r'''
class Box {public int $p;public $q='ready';}
function read(Box $o) {return $o->p;}
function fallback(Box $o) {return [$o->p??7,$o->q??'absent'];}
function size($o) {return strlen($o->q??'absent');}
$r=new ReflectionClass(Box::class);
$init=function($o) {$o->p=11;$o->q='lazy';};
$out=[];
for($i=0;$i<80;$i++) {$o=new Box;$o->p=3;$a=read($o);$b=fallback($o);$c=size($o);}
$out[]=[$a,$b,$c];
$o=new Box;unset($o->q);$out[]=[fallback($o),size($o)];
try {read($o);}catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
foreach(['newLazyGhost','newLazyProxy'] as $method) {
    for($i=0;$i<40;$i++) {
        $lazy=$method==='newLazyGhost'?$r->newLazyGhost($init):$r->newLazyProxy(function() {$o=new Box;$o->p=12;$o->q='proxy';return $o;});
        $a=fallback($lazy);$b=size($lazy);$c=read($lazy);
    }
    $out[]=[$a,$b,$c];
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[3,[3,"ready"],5],[[7,"absent"],6],
        ["Error","Typed property Box::$p must not be accessed before initialization"],
        [[11,"lazy"],4,11],[[12,"proxy"],5,12]]
    assert p.stderr == ""
