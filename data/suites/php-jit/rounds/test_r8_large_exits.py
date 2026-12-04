import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "0053", "1253", "function"])
@pytest.mark.parametrize("kind", ["match", "switch"])
def test_jump_tables_larger_than_the_trace_exit_table(tmp_path, mode, kind):
    count = 540
    if kind == "match":
        cases = ",".join(f"{i}=>{i+1}" for i in range(count))
        body = f"return match($x) {{{cases},default=>-1}};"
    else:
        cases = "".join(f"case {i}:return {i+1};" for i in range(count))
        body = f"switch($x) {{{cases}default:return -1;}}"
    code = (f"function table($x) {{{body}}}\n$out=[];"
            "foreach([0,539,-1,270,0] as $x) {"
            "for($i=0;$i<65;$i++) $r=table($x);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [1, 540, -1, 271, 1]
    assert p.stderr == ""
