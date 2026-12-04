import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "1252", "0054"])
def test_compound_properties_string_bits_arrays_and_temporary_operands(tmp_path, mode):
    cases = [
        ("+=","[0=>1,2=>3]","[0=>9,1=>2]",[1,2,3]),
        ("+=",'"3"','"2.5"',5.5),
        ("-=",'"3"','"2.5"',.5),
        ("*=",'"3"','"2.5"',7.5),
        ("|=",'"ab"','"bc"',"cc"),
        ("&=",'"ab"','"bc"',"`b"),
        ("^=",'"ab"','"bc"',"\x03\x01"),
        ("%=","7.5","3.0",1),
        ("<<=",'"7"',"2",28),
        (">>=",'"-7"',"2",-2),
        (".=",'"abc"',"3","abc3"),
        ("+=","null","2",2),
        ("*=","null","2",0),
    ]
    code = ["class Box {public $p;} function id($x) {return $x;}"]
    for i,(op,_,_,_) in enumerate(cases):
        code.append(f"function f{i}($o,$v) {{$o->p {op} $v;return $o->p;}}")
        code.append(f"function g{i}($o,$v) {{id($o)->p {op} id($v);return $o->p;}}")
        if i in [1,2,3,7,8,9,10,11,12]:
            code.append(f"function h{i}($o,$v) {{$o->p {op} ($v+0);return $o->p;}}")
    code.append("$out=[];")
    for i,(_,left,right,_) in enumerate(cases):
        for fn in ["f","g"] + (["h"] if i in [1,2,3,7,8,9,10,11,12] else []):
            code.append(f"for($j=0;$j<80;$j++) {{$o=new Box;$o->p={left};$r={fn}{i}($o,{right});}}$out[]=$r;")
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["error_reporting=8191"])
    assert p.returncode == 0, p.stderr
    # PHP retains insertion order during array union: keys 0,2,1.
    expected = [result for i,(_,_,_,result) in enumerate(cases)
                for _ in range(3 if i in [1,2,3,7,8,9,10,11,12] else 2)]
    expected[:2] = [{"0":1,"2":3,"1":2}]*2
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1105", "1202", "0054"])
def test_trait_protected_properties_and_cross_file_interface_and_parent_guards(tmp_path, mode):
    (tmp_path / "external.php").write_text('''<?php
interface ExternalI {public function value();}
trait ExternalT {public function external() {return $this->p+1;}}
class ExternalP {protected int $p=3;public static function inherited() {return 8;}}
''')
    code = r'''
require __DIR__.'/external.php';
interface LocalI {public function value();}
trait LocalT {
    public function value() {$this->p=3;$this->p+=2;return ++$this->p;}
    public function inner() {return [$this->p,self::inherited(),static::inherited(),$this->external()];}
}
class A extends ExternalP implements ExternalI,LocalI {use LocalT,ExternalT;}
class B extends A {public static function inherited() {return 9;}}
trait OwnT {public function work() {return $this->p+2;}}
class C implements LocalI {use OwnT;private int $p=4;public function value() {return $this->work();}}
class InternalParent extends Exception {public int $p=3;public function value() {return $this->p;}}
function callit(LocalI $o) {return $o->value();}
$out=[];
foreach([new A,new B] as $o) {
    for($i=0;$i<80;$i++) $r=[callit($o),$o->inner()];$out[]=$r;
}
for($i=0;$i<80;$i++) {$c=callit(new C);$e=(new InternalParent)->value();}
echo json_encode([$out,$c,$e]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[6,[6,8,8,7]],[6,[6,8,9,7]]],6,3]
    assert p.stderr == ""
