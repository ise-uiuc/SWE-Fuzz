import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("function", "0x7FFEBFFF"), ("tracing", "0x7FFEBFFF"),
    ("1253", "0x7FFEBFFF"), ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF"),
    ("1254", "0x7FFEBFFF"), ("1202", "0"), ("function", "0"), ("tracing", "0")])
def test_switch_and_match_with_type_subsets_and_undefined_subjects(tmp_path, mode, opt):
    declarations = []
    calls = ["$out=[];$warnings=[];set_error_handler(function($n,$m) use (&$warnings) {"
             "$warnings[$m]=($warnings[$m]??0)+1;return true;});"]
    cases = [("float", "2.0", [22,99,99]), ("string", "'b'", [99,12,12]),
             ("bool", "false", [20,99,99]), ("array", "[]", [99,99,99]),
             ("int|bool", "false", [20,99,99]),
             ("string|bool", "'b'", [99,12,12]),
             ("int|float", "2", [22,99,22]),
             ("string|float", "2.0", [22,99,99])]
    body = """
    switch($v) {case 0:$a=20;break;case 1:$a=21;break;case 2:$a=22;break;
        case 3:$a=23;break;case 4:$a=24;break;default:$a=99;}
    switch($v) {case 'a':$b=11;break;case 'b':$b=12;break;case 'c':$b=13;break;
        default:$b=99;}
    $c=match($v) {0=>20,1=>21,2=>22,3=>23,4=>24,'a'=>11,'b'=>12,'c'=>13,default=>99};
    return [$a,$b,$c];
    """
    for j,(type_,value,_) in enumerate(cases):
        declarations.append(f"function f{j}({type_} $v) {{" + body + "}")
        declarations.append(f"function r{j}({type_} &$v) {{" + body + "}")
        calls.append(f"$v={value};for($i=0;$i<60;$i++) {{$a=f{j}($v);$b=r{j}($v);}}"
                     "$out[]=$a;$out[]=$b;")
    declarations.append("function absent() {"+body+"}")
    calls.append('for($i=0;$i<60;$i++) $r=absent();$out[]=$r;'
                 'echo json_encode([$out,$warnings]),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations+calls), mode,
                   ["opcache.optimization_level="+opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[row for _,_,row in cases for _ in range(2)]+[[20,99,99]],
                                  {"Undefined variable $v": 300}]
    assert p.stderr == ""
