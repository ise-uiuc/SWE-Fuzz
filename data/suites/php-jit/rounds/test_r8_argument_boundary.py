import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("count", [32767, 32768])
def test_return_trace_inside_pending_call_above_signed_argument_count(tmp_path, count):
    literals = ",".join(["1"]*(count-1))
    code = f'''
function leaf() {{return 7;}}
function target($x) {{return [func_num_args(),func_get_arg(func_num_args()-1)];}}
function work() {{return target({literals},leaf());}}
for($i=0;$i<12;$i++) $r=work();
echo json_encode($r),"\\n";
'''
    p = php_script(tmp_path, code, "tracing", ["opcache.jit_hot_func=1",
                   "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [count, 7]
    assert p.stderr == ""
