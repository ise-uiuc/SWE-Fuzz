import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1105", "1005", "1202", "1252", "0054"])
def test_switch_and_match_reference_and_fallback_types(tmp_path, mode):
    code = r'''
function ints(&$x) {
    switch($x) {case -100:return 1;case 0:return 2;case 100:return 3;
        case 1000:return 4;case 10000:return 5;default:return 6;}
}
function packed(&$x) {
    switch($x) {case 0:case 1:return 1;case 2:return 2;case 3:return 3;
        case 4:return 4;case 5:return 5;default:return 6;}
}
function strings(&$x) {
    switch($x) {case 'aa':return 1;case 'bb':return 2;case 'cc':return 3;
        case 'dd':return 4;case 'ee':return 5;default:return 6;}
}
function mixed(&$x) {
    return match($x) {0,1=>1,2=>2,3=>3,'aa'=>4,'bb'=>5,default=>6};
}
function undefined($set) {
    if($set) $x='aa';
    return match($x) {0=>1,1=>2,'aa'=>3,'bb'=>4,default=>5};
}
$out=[];
foreach([-100,0,1,2,100,1000,10000,'aa','bb','cc','absent',null,false,true,2.0,[],[1]] as $x) {
    for($i=0;$i<100;$i++) $r=[ints($x),packed($x),strings($x),mixed($x)];
    $out[]=$r;
}
for($i=0;$i<80;$i++) $warm=undefined(true);
$errors=[];set_error_handler(function($n,$m) use (&$errors) {$errors[]=$m;return true;});
$cold=undefined(false);
echo json_encode([$out,$warm,$cold,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[
        [1,6,6,6], [2,1,6,1], [6,1,6,1], [6,2,6,2],
        [3,6,6,6], [4,6,6,6], [5,6,6,6], [6,6,1,4],
        [6,6,2,5], [6,6,3,6], [6,6,6,6], [2,1,6,6],
        [2,1,6,6], [1,1,1,6], [6,2,6,6], [6,6,6,6], [6,6,6,6]],
        3,5,["Undefined variable $x"]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1202"])
@pytest.mark.parametrize("value", [0, 8, "aa", "missing"])
def test_constant_switch_tables_without_optimizer_folding(tmp_path, mode, value):
    literal = json.dumps(value)
    code = f'''function f() {{
        $a=0;$b=0;$c=0;
        switch({literal}) {{case 0:$a=1;break;case 1:$a=2;break;case 2:$a=3;break;
            case 3:$a=4;break;case 4:$a=5;break;default:$a=6;}}
        switch({literal}) {{case "aa":$b=1;break;case "bb":$b=2;break;
            case "cc":$b=3;break;default:$b=6;}}
        $c=match({literal}) {{0=>1,1=>2,"aa"=>3,"bb"=>4,default=>6}};
        return [$a,$b,$c];
    }}
    for($i=0;$i<80;$i++) $r=f();echo json_encode($r),"\\n";
    '''
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {
        0: [1,6,1], 8: [6,6,6], "aa": [6,1,3],
        "missing": [6,6,6]}[value]
    assert p.stderr == ""
