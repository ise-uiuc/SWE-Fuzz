import json
import operator

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("1235", []), ("0054", []),
    ("tracing", ["opcache.jit_max_loop_unrolls=1"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
    ("tracing", ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=1"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
])
def test_zero_comparisons_after_increment_decrement_add_and_subtract(tmp_path, mode, options):
    code = []
    expected = []
    updates = [("--$n", lambda n: n-1), ("$n--", lambda n: n),
               ("++$n", lambda n: n+1), ("$n++", lambda n: n),
               ("$n-1", lambda n: n-1), ("$n+1", lambda n: n+1)]
    ops = [("==", operator.eq), ("!=", operator.ne), ("<", operator.lt),
           ("<=", operator.le), (">", operator.gt), (">=", operator.ge),
           ("===", operator.eq), ("!==", operator.ne)]
    functions = []
    for u, (expr, _) in enumerate(updates):
        for o, (op, _) in enumerate(ops):
            for side in [0, 1]:
                name = f"f{u}_{o}_{side}"
                condition = f"({expr}) {op} 0" if side == 0 else f"0 {op} ({expr})"
                code.append(f'''function {name}(int $start) {{
                    $out=[];for($i=0;$i<24;$i++) {{
                        $n=$start;if({condition}) $out[]=[$n,1];else $out[]=[$n,2];
                    }}return [$out[0],$out[23]];
                }}''')
                functions.append((name, u, o, side))
    code.append("$out=[];")
    for name, u, o, side in functions:
        for n in [-1, 0, 1]:
            code.append(f"$out[]={name}({n});")
            value = updates[u][1](n)
            final_n = n-1 if u in [0, 1] else n+1 if u in [2, 3] else n
            left, right = (value, 0) if side == 0 else (0, value)
            row = [final_n, 1 if ops[o][1](left, right) else 2]
            expected.append([row, row])
    code.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == expected
    if not options or "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("0054", []), ("1253", []),
    ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.jit_max_side_traces=1"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
])
def test_loop_phi_type_changes_array_guards_and_live_constants(tmp_path, mode, options):
    code = r'''
function work($n,$cut) {
    $a=[3,4];$sum=0;$value=2;$fixed=13;$float=2.5;$nil=null;$flag=false;
    for($i=0;$i<$n;$i++) {
        if($i==$cut) {$a=[0=>5,"key"=>6];$value=1.5;$flag=true;}
        $sum+=$a[0]+$value;
        if($i>$cut) {$sum+=0.5;$nil=true;}
    }
    return [$sum,$value,$fixed,$float,$nil,$flag,$a];
}
$out=[];
foreach([35,0,59,80] as $cut) {
    for($j=0;$j<40;$j++) $r=work(60,$cut);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    expected = []
    for cut in [35, 0, 59, 80]:
        changed = cut < 60
        total = sum((6.5 if i >= cut else 5) + (.5 if i > cut else 0) for i in range(60))
        expected.append([total, 1.5 if changed else 2, 13, 2.5,
                         True if cut < 59 else None, changed,
                         {"0": 5, "key": 6} if changed else [3, 4]])
    assert json.loads(p.stdout) == expected
    if not options or "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""
