import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "1215", "1105", "1005", "1252", "0054"])
def test_constant_shift_widths_negative_counts_and_modulo_minus_one(tmp_path, mode):
    code = []
    for i, sig in enumerate(["int ", "", "&"]):
        code.append(f'''function f{i}({sig}$x) {{
            $a=$x<<64;$b=$x>>64;$c=$x<<65;$d=$x>>65;
            $e=$x%-1;$f=$x%1;$g=$x%2;
            return [$a,$b,$c,$d,$e,$f,$g];
        }}''')
        for j, expr in enumerate(["$x<<-1", "$x>>-1", "$x%0"]):
            code.append(f"function e{i}_{j}({sig}$x) {{return {expr};}}")
    code.append("$out=[];$errors=[];")
    for i in range(3):
        for literal in ["7", "-7", "PHP_INT_MAX"]:
            code.append(f"$x={literal};for($j=0;$j<80;$j++) $r=f{i}($x);$out[]=$r;")
        for j in range(3):
            code.append(f'''$x=3;try {{e{i}_{j}($x);}}
                catch(Throwable $e) {{$errors[]=[get_class($e),$e->getMessage()];}}''')
    code.append('echo json_encode([$out,$errors]),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    rows = [[0,-1 if x<0 else 0,0,-1 if x<0 else 0,0,0,
             (abs(x)%2)*(-1 if x<0 else 1)]
            for x in [7,-7,2**63-1]]
    errors = [["ArithmeticError","Bit shift by negative number"]]*2 + [
        ["DivisionByZeroError","Modulo by zero"]]
    assert json.loads(p.stdout) == [rows*3,errors*3]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "1252", "0054"])
def test_same_operand_math_compounds_and_polymorphic_numeric_values(tmp_path, mode):
    code = r'''
function same($x) {
    $a=$x+$x;$b=$x-$x;$c=$x*$x;$d=$x/$x;$e=$x%$x;
    $f=$x&$x;$g=$x|$x;$h=$x^$x;
    $x+=$x;$x-=$x;return [$a,$b,$c,$d,$e,$f,$g,$h,$x];
}
function calc($x,$y) {
    $a=$x;$a+=$y;$b=$x;$b-=$y;$c=$x;$c*=$y;$d=$x;$d/=$y;
    return [$a,$b,$c,$d];
}
$out=[];
foreach([3,3.5,'3','3.5'] as $x) {
    for($i=0;$i<80;$i++) $r=same($x);$out[]=$r;
}
foreach([[3,2],[3.5,2],[3,2.5],[3.5,2.5],['3',2],[3,'2.5']] as [$x,$y]) {
    for($i=0;$i<80;$i++) $r=calc($x,$y);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, ["error_reporting=8191"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        [6,0,9,1,0,3,3,0,0], [7,0,12.25,1,0,3,3,0,0],
        [6,0,9,1,0,"3","3","\x00",0],
        [7,0,12.25,1,0,"3.5","3.5","\x00\x00\x00",0],
        [5,1,6,1.5], [5.5,1.5,7,1.75], [5.5,.5,7.5,1.2],
        [6,1,8.75,1.4], [5,1,6,1.5], [5.5,.5,7.5,1.2]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", [(m,"0x7FFEBFFF") for m in
    ["function", "tracing", "1105", "1005", "1252", "0054"]] + [("function","0"),("1202","0")])
def test_strict_identity_constant_types_arrays_and_short_circuit(tmp_path, mode, opt):
    groups = [("null ", "null", None), ("false ","false",False),
              ("true ","true",True), ("array ","[]",[]),
              ("array ","[1]",[1]), ("string ",'"ab"',"ab"),
              ("int ","2",2), ("float ","2.0",2.0)]
    code = ["function yes() {return true;} function no() {return false;}"]
    expected = []
    for i, (sx,lx,x) in enumerate(groups):
        for j, (sy,ly,y) in enumerate(groups):
            code.append(f'''function f{i}_{j}({sx}$x,{sy}$y) {{
                $r=[];if($x===$y) $r[]=1;else $r[]=2;
                if($x!==$y) $r[]=3;else $r[]=4;
                $r[]=($x===$y)&&yes();$r[]=($x===$y)||no();
                $r[]=($x!==$y)&&yes();$r[]=($x!==$y)||no();
                $r[]=$x===$y;$r[]=$x!==$y;return $r;
            }}''')
            identical = type(x) is type(y) and x == y
            expected.append([1 if identical else 2,4 if identical else 3,
                             identical,identical,not identical,not identical,
                             identical,not identical])
    code.append("$out=[];")
    for i,(_,lx,_) in enumerate(groups):
        for j,(_,ly,_) in enumerate(groups):
            code.append(f"for($k=0;$k<80;$k++) $r=f{i}_{j}({lx},{ly});$out[]=$r;")
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
