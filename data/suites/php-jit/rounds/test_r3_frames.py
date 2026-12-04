import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "0054"])
def test_bound_closure_this_fetches_and_updates(tmp_path, mode):
    code = r'''
class Box {public int $p=10;public array $a=[2];public function value() {return $this->p;}}
function sink($x) {return $x;}
function bump(&$x) {$x+=2;return $x;}
$o=new Box;
$functions=[
    function() {$this->p=10;return $this->p;},
    function() {$this->p=10;$this->p+=2;return $this->p;},
    function() {$this->p=10;return [++$this->p,$this->p++,$this->p];},
    function() {$this->p=10;return [--$this->p,$this->p--,$this->p];},
    function() {return [$this->p??5,isset($this->p),$this->value()];},
    function() {return sink($this->p);},
    function() {$this->p=10;return bump($this->p);},
    function() {$this->a=[2];$this->a[0]+=3;return $this->a;},
    function() {$this->p=10;return [$this,$this->p,$this->value()];},
];
$out=[];foreach($functions as $f) {$g=$f->bindTo($o);for($i=0;$i<80;$i++) $r=$g();$out[]=$r;}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [10,12,[11,11,12],[9,9,8],[8,True,8],8,12,[5],
                                  [{"p":10,"a":[5]},10,10]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("1105", []), ("1054", []),
    ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
])
def test_many_live_integer_and_float_registers_on_loop_side_exits(tmp_path, mode, options):
    count = 48
    code = ["function work(array $a,$stop) {"]
    for i in range(count):
        code.append(f"$i{i}=$a[{2*i}];$f{i}=$a[{2*i+1}];")
    code.append("for($j=0;$j<20;$j++) {")
    for i in range(count):
        code.append(f"$i{i}+=$j;$f{i}+=0.5;")
    code.append("if($j==$stop) break;}")
    code.append("return [" + ",".join(f"$i{i},$f{i}" for i in range(count)) + "];}")
    code.append('$a=[];for($i=0;$i<48;$i++) {$a[]=2+$i;$a[]=2.5+$i;}'
                '$out=[];foreach([99,8,3,0,19] as $s) {'
                'for($k=0;$k<30;$k++) $r=work($a,$s);$out[]=$r;}'
                'echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    expected = []
    for stop in [99,8,3,0,19]:
        steps = min(stop+1,20)
        expected.append([v for i in range(count)
                         for v in [2+i+steps*(steps-1)//2,2+i+.5+steps*.5]])
    assert json.loads(p.stdout) == expected
    if "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""
