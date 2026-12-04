import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("function",[]),("tracing",[]),("1054",[]),("0054",[]),
    ("tracing",["opcache.jit_debug=4190214"]),
    ("tracing",["opcache.jit_hot_func=1","opcache.jit_hot_loop=0","opcache.jit_hot_return=0"]),
    ("tracing",["opcache.jit_hot_side_exit=0"]),
])
def test_nested_numeric_temporaries_live_across_ternary_side_exit(tmp_path, mode, options):
    count = 36
    expression = "($flag ? 10 : 20)"
    for i in reversed(range(count)):
        expression = f"(($a[{i}]+{i+1})+{expression})"
    code = f'''function sum(array $a,$flag) {{return {expression};}}
    $out=[];
    foreach([range(0,35),array_map(fn($x)=>$x+0.5,range(0,35))] as $a) {{
        foreach([true,false,true,false] as $flag) {{
            for($j=0;$j<80;$j++) $r=sum($a,$flag);$out[]=$r;
        }}
    }}
    echo json_encode($out),"\\n";
    '''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == [1306,1316,1306,1316,1324,1334,1324,1334]
    if "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""
