import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1253", "0053", "1202"])
def test_irreducible_goto_graph_keeps_both_loop_entries_correct(tmp_path, mode):
    code = r'''
function irreducible($n,$flag) {
    $x=0;$y=0;
    if($flag) goto a;
    goto b;
a: ++$x;--$n;if($n<0) goto end;
b: ++$y;if($n>0) goto a;
end: return [$x,$y,$n];
}
$out=[];
foreach([true,false] as $flag) {
    for($i=0;$i<80;$i++) $r=irreducible(20,$flag);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[20,20,0],[20,21,0]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1001", "0001", "0101", "1101", "1211", "1231"])
def test_single_opcode_functions_with_optional_receive_entries(tmp_path, mode):
    code = r'''
function empty_body() {}
function one_optional($x=3) {}
function two_optional($x=3,$y=4) {}
function typed_optional(int $x=3,int $y=4) {}
function required_then_optional($x,$y=4) {}
function typed_required_then_optional(int $x,int $y=4) {}
for($i=0;$i<80;$i++) {
    $r=[empty_body(),one_optional(),one_optional(8),two_optional(),
        two_optional(8),two_optional(8,9),typed_optional(),typed_optional(8),
        typed_optional(8,9),required_then_optional(8),required_then_optional(8,9),
        typed_required_then_optional(8),typed_required_then_optional(8,9)];
}
echo json_encode($r),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [None]*13
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [
    ("tracing", []), ("function", []), ("0053", []), ("1253", []),
    ("tracing", ["zend_test.observer.enabled=1", "zend_test.observer.observe_all=1",
                  "zend_test.observer.show_output=0"]),
])
def test_return_cleanup_of_more_than_one_hundred_live_local_variables(tmp_path, mode, options):
    count = 112
    code = ["function work(array $a) {"]
    for j in range(count):
        code.append(f"$v{j}=$a[{j}];")
    code.append("return ["+",".join(f"$v{j}" for j in range(count))+"];}")
    code.append("$a=[];for($i=0;$i<112;$i++) $a[]='v'.$i;"
                "for($i=0;$i<60;$i++) $r=work($a);"
                'echo json_encode($r),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, options)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [f"v{j}" for j in range(count)]
    assert p.stderr == ""


def test_trace_table_rejects_an_allocation_larger_than_opcache_shared_memory(run_cli, tmp_path):
    p = run_cli("-n", "-d", "opcache.enable_cli=1", "-d", "opcache.jit=tracing",
                "-d", "opcache.jit_buffer_size=1M", "-d", "opcache.memory_consumption=32",
                "-d", "opcache.jit_max_root_traces=2147483647", "-r", 'echo "unreachable";',
                cwd=tmp_path)
    assert p.exit_code == 254
    assert p.stdout == ""
    assert p.stderr.endswith("Fatal Error Could not allocate JIT root traces buffer!\n")
