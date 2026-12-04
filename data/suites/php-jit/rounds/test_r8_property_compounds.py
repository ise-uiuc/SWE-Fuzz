import json

import pytest

from test_r1_workloads import php_script


CONFIGS = [(m, o) for m in ["function", "tracing", "1253", "0053", "0153", "1254"]
           for o in ["0", "0x7FFEBFFF"]]


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_property_compounds_with_array_string_and_reference_operands(tmp_path, mode, opt):
    # Separate functions keep each operand type visible to trace inference.
    cases = [
        ("+=", "[1=>2]", "[1=>9,2=>3]", {"1": 2, "2": 3}),
        ("|=", "'AB'", "'12'", "qr"),
        ("&=", "'AB'", "'12'", "\x01\x02"),
        ("^=", "'AB'", "'12'", "pp"),
        ("+=", "'12'", "3", 15),
        ("-=", "'12'", "3", 9),
        ("*=", "'12'", "3", 36),
        ("<<=", "12", "2", 48),
        (">>=", "12", "2", 3),
        ("%=", "12", "5", 2),
        (".=", "'a'", "'b'", "ab"),
    ]
    definitions = ["class Box {public $p;}", "function value($x) {return $x;}"]
    calls = ["$out=[];"]
    expected = []
    for j, (op, left, right, result) in enumerate(cases):
        for receiver in ["$o", "$a[0]"]:
            for operand in [right, "value(" + right + ")"]:
                name = "work_" + str(len(expected))
                definitions.append(f"function {name}(Box $o) {{$a=[$o];{receiver}->p {op} {operand};return $o->p;}}")
                calls.append(f"for($i=0;$i<65;$i++) {{$o=new Box;$o->p={left};$ref=&$o->p;$r={name}($o);}}$out[]=$r;")
                expected.append(result)
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(definitions + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_this_fetch_lifetimes_across_calls_and_compound_exceptions(tmp_path, mode, opt):
    code = r'''
function value($x) {return $x;}
function plain($x) {return $x;}
function bump(&$x) {$x+=1;return $x;}
class Box {
    public $p=12;
    public function work($f) {
        $a=$this;$a->p=value(3);$b=$this;$b->p+=value(2);
        $c=$this;$r=$f($c->p);return [$r,$this->p];
    }
    public function shift($n) {$x=$this;$x->p<<=$n;return $x->p;}
    public function mod($n) {$x=$this;$x->p%=$n;return $x->p;}
    public function own($n) {$x=$this;$x->p+=$x;}
}
$out=[];
foreach(['plain','bump'] as $f) {
    for($i=0;$i<70;$i++) $r=(new Box)->work($f);$out[]=$r;
}
foreach(['shift','mod','own'] as $f) {
    for($i=0;$i<70;$i++) {
        $o=new Box;
        try {$r=$o->$f($f==='shift'?-1:0);}
        catch(Throwable $e) {$r=[get_class($e),$e->getMessage(),$o->p];}
    }
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[5, 5], [6, 6],
        ["ArithmeticError", "Bit shift by negative number", 12],
        ["DivisionByZeroError", "Modulo by zero", 12],
        ["TypeError", "Unsupported operand types: int + Box", 12]]
    assert p.stderr == ""
