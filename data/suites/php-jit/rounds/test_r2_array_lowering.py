import json

import pytest

from test_r1_workloads import php_script


MODES = ["function", "tracing", "1202", "1252", "1253", "0054"]


@pytest.mark.parametrize("mode", MODES)
def test_constant_keys_holes_nulls_and_array_layout_changes(tmp_path, mode):
    keys = [0, 1, -1, 2**32, "key", "12", ""]
    code = []
    for i, key in enumerate(keys):
        literal = json.dumps(key)
        code.append(f'''function f{i}(array $a) {{
            $bits=0;
            if(isset($a[{literal}])) $bits|=1;
            if(!isset($a[{literal}])) $bits|=2;
            return [$bits,$a[{literal}]??"fallback",isset($a[{literal}]),empty($a[{literal}])];
        }}''')
    code.append("$out=[];")
    for i, key in enumerate(keys):
        literal = json.dumps(key)
        code.append(f'''foreach([[{literal}=>4],[{literal}=>null],[],[{literal}=>"s"],
            [{literal}=>[1,2]]] as $a) {{
                for($i=0;$i<80;$i++) $r=f{i}($a);$out[]=$r;
            }}''')
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode)
    assert p.returncode == 0, p.stderr
    rows = [[1, 4, True, False], [2, "fallback", False, True],
            [2, "fallback", False, True], [1, "s", True, False],
            [1, [1, 2], True, False]]
    assert json.loads(p.stdout) == rows * len(keys)
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [(m, []) for m in MODES] + [
    ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
    ("tracing", ["opcache.jit_max_side_traces=0"])])
def test_temporary_container_key_and_reference_values_on_side_exits(tmp_path, mode, options):
    code = r'''
function array_temp($a) {return array_merge([],$a);}
function key_temp($k) {return strtolower($k);}
function read($a,$k) {return array_temp($a)[key_temp($k)];}
function coalesce($a,$k) {return array_temp($a)[key_temp($k)]??"fallback";}
function present($a,$k) {
    $b=0;if(isset(array_temp($a)[key_temp($k)])) $b|=1;
    if(!isset(array_temp($a)[key_temp($k)])) $b|=2;return $b;
}
$out=[];$errors=[];
set_error_handler(function($n,$m) use (&$errors) {$errors[]=$m;return true;});
foreach([3,2.5,"str",[1,2],null,false,true] as $v) {
    $a=["key"=>&$v];
    for($i=0;$i<80;$i++) $r=[read($a,"KEY"),coalesce($a,"KEY"),present($a,"KEY")];
    $out[]=$r;
}
$out[]=[read([],"KEY"),coalesce([],"KEY"),present([],"KEY")];
echo json_encode([$out,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    expected = [[v, "fallback" if v is None else v, 2 if v is None else 1]
                for v in [3, 2.5, "str", [1, 2], None, False, True]]
    expected.append([None, "fallback", 2])
    assert json.loads(p.stdout) == [expected, ['Undefined array key "key"']]
    if not options or "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_foreach_holes_live_keys_and_overwriting_refcounted_values(tmp_path, mode):
    code = r'''
function walk(array $a) {
    $key=[1];$value=(object)["p"=>2];$out=[];
    foreach($a as $key=>$value) $out[]=[$key,$value];
    return [$out,$key,$value];
}
function walk_refs(array $a) {
    $key="old";$value=[9];$copy=$a;
    foreach($a as $key=>&$value) $value+=1;
    unset($value);return [$a,$copy,$key];
}
$packed=[1,2,3,4];unset($packed[1]);
$hashed=["a"=>1,100=>2,"b"=>3];unset($hashed[100]);
$refs=[1,2];$r=&$refs[0];
$out=[];
foreach([[],[1,2],$packed,$hashed,$refs,[null,false,"x",[1,2]]] as $a) {
    for($i=0;$i<80;$i++) $row=walk($a);$out[]=$row;
}
for($i=0;$i<80;$i++) {$a=walk_refs([1,2]);$b=walk_refs(["x"=>3,"y"=>4]);}
echo json_encode([$out,$a,$b]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[
        [[], [1], {"p": 2}], [[[0, 1], [1, 2]], 1, 2],
        [[[0, 1], [2, 3], [3, 4]], 3, 4], [[["a", 1], ["b", 3]], "b", 3],
        [[[0, 1], [1, 2]], 1, 2], [[[0, None], [1, False], [2, "x"], [3, [1, 2]]], 3, [1, 2]]],
        [[2, 3], [1, 2], 1], [{"x": 4, "y": 5}, {"x": 3, "y": 4}, "y"]]
    assert p.stderr == ""
