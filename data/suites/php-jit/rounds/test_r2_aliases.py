import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opts", [
    ("function", []), ("tracing", []), ("1235", []), ("1202", []),
    ("0054", []), ("1253", []),
    ("tracing", ["opcache.jit_debug=4190214"]),
    ("tracing", ["opcache.optimization_level=0"]),
])
def test_symbol_table_alias_guards_across_opcode_families(tmp_path, mode, opts):
    code = r'''
function aliased($data) {
    extract($data,EXTR_REFS);
    $x=$a+$b; $y=$a-$b; $z=$a*$b;
    $old=$a++; $pre=++$a; $a--; --$a;
    $plus=($a+=2); $minus=($a-=1); $mul=($a*=2);
    $div=($a/=2); $assign=($a=$b+2);
    $bits=($b<<1)|($b^2);$mod=$b%2;
    $comparison=[$a==$b,$a!=$b,$a<$b,$a<=$b,$a===$b,$a!==$b];
    $bools=[!$a,(bool)$a,$a&&$b,$a||$b,isset($a),empty($a)];
    $text=$s."!";$text.="?";$s.=".";
    $v=$arr[$key];$arr[$key]+=2;$o->p=$a;$o->p+=1;
    return [$x,$y,$z,$old,$pre,$plus,$minus,$mul,$div,$assign,$bits,$mod,
            $comparison,$bools,$text,$s,$v,$arr[$key],$o->p,count($arr),strlen($s)];
}
$out=[];
foreach([3,3.5] as $a) {
    for($i=0;$i<80;$i++) {
        $data=["a"=>$a,"b"=>2,"s"=>"hi","arr"=>["k"=>4],"key"=>"k","o"=>(object)["p"=>0]];
        $r=aliased($data);
    }$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, opts)
    assert p.returncode == 0, p.stderr[-1000:]
    expected = []
    for a in [3, 3.5]:
        expected.append([a+2, a-2, a*2, a, a+2, a+2, a+1, (a+1)*2, a+1,
                         4, 4, 0, [False, True, False, False, False, True],
                         [False, True, True, True, True, False], "hi!?", "hi.", 4, 6, 5, 1, 3])
    assert json.loads(p.stdout) == expected
    if not opts or "opcache.jit_debug=4190214" not in opts:
        assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1202", "1252"])
def test_multiple_global_bindings_missing_globals_and_nested_borrowed_values(tmp_path, mode):
    code = r'''
class Container {public array $data;public $child;public function __construct() {
    $this->data=["k"=>["n"=>4]];$this->child=(object)["p"=>[3,5]];
}}
function globals_work($v) {
    global $gx,$gy,$gz,$ga,$go;
    $gx=$v;$gy=$gx+2;$gz??=7;
    $ga["k"]=$gy;$go->p=$ga["k"];
    return [$gx,$gy,$gz,$ga["k"],$go->p];
}
function borrowed(Container $o) {
    $a=$o->data["k"]["n"];
    $b=$o->child->p[0];
    $c=isset($o->data["k"]["n"]);
    $d=isset($o->child->p[1]);
    return [$a,$b,$c,$d,$o->data["missing"]["n"]??9,count($o->child->p)];
}
$out=[];
foreach([3,3.5] as $v) {
    for($i=0;$i<80;$i++) {
        unset($GLOBALS["gx"],$GLOBALS["gy"],$GLOBALS["gz"]);
        $ga=["k"=>1];$go=(object)["p"=>0];$r=globals_work($v);
        $b=borrowed(new Container);
    }$out[]=$r;
}
echo json_encode([$out,$b]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[[3, 5, 7, 5, 5], [3.5, 5.5, 7, 5.5, 5.5]],
                                  [4, 3, True, True, 9, 2]]
    assert p.stderr == ""
