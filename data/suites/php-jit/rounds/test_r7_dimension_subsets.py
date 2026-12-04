import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [(m, o) for m in ["function", "tracing", "1253", "0053", "0153"]
                                     for o in ["0", "0x7FFEBFFF"]])
def test_dimension_reads_with_restricted_container_union_types(tmp_path, mode, opt):
    types = ["array", "string", "ArrayAccess", "array|string", "array|ArrayAccess",
             "string|ArrayAccess", "array|string|ArrayAccess"]
    declarations = [r'''
class Offset implements ArrayAccess {
    private $a;
    public function __construct($a) {$this->a=$a;}
    public function offsetGet(mixed $k): mixed {return $this->a[$k]??null;}
    public function offsetExists(mixed $k): bool {return isset($this->a[$k]);}
    public function offsetSet(mixed $k,mixed $v): void {$this->a[$k]=$v;}
    public function offsetUnset(mixed $k): void {unset($this->a[$k]);}
}
''']
    calls = ["$out=[];"]
    expected = []
    for j, typ in enumerate(types):
        for ref in ["", "&"]:
            name = f"read_{j}_{int(bool(ref))}"
            declarations.append(f"function {name}({typ} {ref}$a,int|string {ref}$key) {{"
                "return [$a[$key],isset($a[$key]),empty($a[$key]),$a[$key]??'fallback'];}")
            containers = []
            if "array" in typ:
                containers.append(("[1=>'v']", "v"))
            if "string" in typ:
                containers.append(("'abc'", "b"))
            if "ArrayAccess" in typ:
                containers.append(("new Offset([1=>'v'])", "v"))
            for literal, value in containers:
                for key in ["1", "'1'"]:
                    calls.append(f"$a={literal};$key={key};"
                                 f"for($i=0;$i<60;$i++) $r={name}($a,$key);$out[]=$r;")
                    expected.append([value, True, False, value])
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", [(m, o) for m in ["function", "tracing", "1253", "0053"]
                                     for o in ["0", "0x7FFEBFFF"]])
def test_computed_integer_keys_and_undefined_key_fallbacks(tmp_path, mode, opt):
    code = r'''
function computed(array $a,int $seed) {
    $key=$seed+3;
    return [$a[$key],$a[$key]??7,isset($a[$key]),empty($a[$key])];
}
function conditional(array $a,$set) {
    if($set) $key=1;
    return [$a[$key],$a[$key]??7,isset($a[$key]),empty($a[$key])];
}
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$out=[];
foreach([[3=>4],[],[20=>4]] as $a) {
    for($i=0;$i<60;$i++) $r=computed($a,0);$out[]=$r;
}
foreach([true,false] as $set) {
    for($i=0;$i<60;$i++) $r=conditional([1=>4,''=>5],$set);$out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode,
                   ["opcache.optimization_level=" + opt, "error_reporting=24575"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[
        [4, 4, True, False], [None, 7, False, True], [None, 7, False, True],
        [4, 4, True, False], [5, 5, True, False],
    ], {"Undefined array key 3": 120, "Undefined variable $key": 240,
        "Using null as an array offset is deprecated, use an empty string instead": 240}]
    assert p.stderr == ""
