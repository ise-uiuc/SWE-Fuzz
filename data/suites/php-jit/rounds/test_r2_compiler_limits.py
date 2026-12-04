import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("tracing", []), ("tracing", ["opcache.jit_max_exit_counters=1"]),
    ("tracing", ["opcache.jit_max_trace_length=64"]),
    ("tracing", ["opcache.jit_buffer_size=4K"]),
    ("tracing", ["opcache.jit_debug=196608", "opcache.jit_max_root_traces=4"]),
    ("0054", []), ("function", ["opcache.jit_buffer_size=8K"]),
    ("1235", ["opcache.jit_buffer_size=8K"]),
])
def test_many_array_updates_when_trace_compilation_hits_limits(tmp_path, mode, options):
    count = 300
    body = "\n".join(f"++$a[{i}];" for i in range(count))
    code = f'''function large(array $a) {{
        for($j=0;$j<20;$j++) {{{body}}}return $a;
    }}
    $a=range(0,{count-1});$r=large($a);
    $a[0]=1.5;$r2=large($a);
    echo json_encode([$r,$r2]),"\\n";
    '''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    first = list(range(20, count+20))
    assert json.loads(p.stdout) == [first, [21.5] + first[1:]]
    if "opcache.jit_debug=196608" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("mode,options", [
    ("tracing", []), ("tracing", ["opcache.jit_debug=196608"]),
    ("tracing", ["opcache.jit_max_trace_length=32"]),
    ("tracing", ["opcache.jit_max_root_traces=8", "opcache.jit_max_side_traces=1"]),
    ("tracing", ["opcache.jit_buffer_size=4K"]),
    ("function", []), ("1215", []), ("1235", []),
])
def test_many_distinct_functions_and_deep_nested_call_frames(tmp_path, mode, options):
    code = []
    for i in range(80):
        code.append(f"function leaf{i}(int $x): int {{return $x+{i};}}")
    for i in range(72):
        expr = f"deep{i+1}($x)+1" if i < 71 else "$x"
        code.append(f"function deep{i}(int $x): int {{return {expr};}}")
    code.append("function wide($x) {")
    for i in range(80):
        code.append(f"$x=leaf{i}($x);")
    code.append("return $x;}")
    code.append('for($j=0;$j<40;$j++) {$a=wide(1);$b=deep0(1);} '
                'echo json_encode([$a,$b]),"\\n";')
    p = php_script(tmp_path, "\n".join(code), mode, options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert p.stdout == "[3161,72]\n"
    if "opcache.jit_debug=196608" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("options", [[], ["opcache.jit_debug=196608"],
    ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]])
def test_trace_with_many_independent_hash_lookup_guards(tmp_path, options):
    count = 300
    body = "\n".join(f'$s+=$a["key{i}"];' for i in range(count))
    code = f'''function guarded(array $a) {{$s=0;
        for($j=0;$j<20;$j++) {{{body}}}return $s;
    }}
    $a=[];for($i=0;$i<{count};$i++) $a["key".$i]=$i;
    $s=guarded($a);$a["key0"]=1.5;$s2=guarded($a);
    echo json_encode([$s,$s2]),"\\n";
    '''
    p = php_script(tmp_path, code, options=options)
    assert p.returncode == 0, p.stderr[-1000:]
    assert json.loads(p.stdout) == [897000, 897030]
    if "opcache.jit_debug=196608" not in options:
        assert p.stderr == ""
