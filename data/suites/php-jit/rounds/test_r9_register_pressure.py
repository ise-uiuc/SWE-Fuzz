import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153", "function"])
@pytest.mark.parametrize("count", [24, 64, 128])
@pytest.mark.parametrize("floating", [False, True])
def test_live_numeric_cvs_are_reconstructed_at_hot_branch_exits(tmp_path, mode, count, floating):
    definitions = []
    values = []
    for j in range(count):
        expression = f"$seed*{j + 0.25}" if floating else f"($seed+{j})^($seed<<{j % 3})"
        definitions.append(f"$v{j}={expression};")
        values.append(3.0 * (j + 0.25) if floating else (3 + j) ^ (3 << (j % 3)))
    # Every value stays live through the branch. Pairwise subtraction also
    # prevents the front end from reducing the whole expression to one sum.
    expression = "$adjust"
    expected = []
    for j in reversed(range(count)):
        expression = f"($v{j}-({expression}))"
    for flag in [True, False, True, False]:
        value = 0.5 if flag else 1.5
        for v in reversed(values):
            value = v - value
        expected.append(value)
    code = (f"function work({'float' if floating else 'int'} $seed,$flag) {{"
            + "".join(definitions)
            + f"if($flag) {{$adjust=0.5;}}else {{$adjust=1.5;}}return {expression};}}"
            + "$out=[];foreach([true,false,true,false] as $flag) {"
              "for($i=0;$i<80;$i++) $r=work(3,$flag);$out[]=$r;}"
              'echo json_encode($out),"\\n";')
    p = php_script(tmp_path, code, mode, ["opcache.optimization_level=0x7FFEBFFF", "opcache.jit_max_trace_length=1024",
                   "opcache.jit_hot_func=1", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
