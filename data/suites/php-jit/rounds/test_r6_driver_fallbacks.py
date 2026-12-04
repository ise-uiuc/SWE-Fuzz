import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1105", "1253", "0053", "1202"])
def test_proven_nonobject_and_missing_return_opcodes_use_vm_errors(tmp_path, mode):
    code = r'''
function assign(int $o) {$o->p=2;}
function add(int $o) {$o->p+=2;}
function increment(int $o) {return ++$o->p;}
function read(int $o) {return $o->p;}
function method(int $o) {return $o->work();}
function missing(): int {}
function bad_constant(): int {return [];}
function resource_check($r) {return [is_resource($r),get_resource_type($r)];}
$out=[];$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
foreach(['assign','add','increment','read','method','missing','bad_constant'] as $f) {
    for($i=0;$i<60;$i++) {
        try {$r=$f(2);}catch(Throwable $e) {$r=[get_class($e),$e->getMessage()];}
    }
    $out[]=$r;
}
$stream=fopen(__DIR__.'/data','w+');
for($i=0;$i<60;$i++) $r=resource_check($stream);
$out[]=$r;fclose($stream);$out[]=resource_check($stream);
echo json_encode([$out,$warnings]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[
        ['Error','Attempt to assign property "p" on int'],
        ['Error','Attempt to assign property "p" on int'],
        ['Error','Attempt to increment/decrement property "p" on int'],
        None,['Error','Call to a member function work() on int'],
        ['TypeError','missing(): Return value must be of type int, none returned'],
        ['TypeError','bad_constant(): Return value must be of type int, array returned'],
        [True,'stream'],[False,'Unknown']],
        {'Attempt to read property "p" on int':60}]
    assert p.stderr == ""
    assert (tmp_path / "data").read_bytes() == b""


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1105", "1202", "1253", "0053"])
def test_dynamic_argument_sends_past_twelve_quick_flags(tmp_path, mode):
    sig = ",".join(f"$a{i}" for i in range(16))
    literals = ",".join(str(i) for i in range(16))
    variables = ",".join(["$v"]*16)
    returned = ",".join(["value($v)"]*16)
    sums = "+".join(f"$a{i}" for i in range(16))
    code = f'''
function target({sig}) {{return [{sums},func_num_args()];}}
function value($v) {{return $v;}}
function literals($f) {{return $f({literals});}}
function variables($f,$v) {{return $f({variables});}}
function returned($f,$v) {{return $f({returned});}}
for($i=0;$i<80;$i++) {{
    $a=literals('target');$b=variables('target',3);$c=returned('target',4);
}}
echo json_encode([$a,$b,$c]),"\\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[120,16],[48,16],[64,16]]
    assert p.stderr == ""
