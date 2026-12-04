import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "1252", "1253", "function"])
def test_cached_hot_functions_continue_when_shared_opcode_memory_is_full(tmp_path, mode):
    code = r'''
function hot($x,$flag) {
    $a=$x+1;$b=$x+2;$c=$x+3;$d=$x+4;
    if($flag) return [$a+$b,$c+$d];
    return [$a-$b,$c-$d];
}
// The running script is already cached. Fill the remaining shared memory
// before its first hot call so exit metadata must compete with cached code.
for($i=0;$i<512;$i++) {
    $s=opcache_get_status(false);
    if($s['cache_full']) break;
    $free=$s['memory_usage']['free_memory'];
    $size=max(1,min(65536,$free-2048));
    $path=__DIR__.'/fill'.$i.'.php';
    file_put_contents($path,"<?php return '".$i.str_repeat('x',$size)."';");
    opcache_compile_file($path);
}
$full=opcache_get_status(false)['cache_full'];
$out=[];foreach([true,false,true,false] as $flag) {
    for($j=0;$j<80;$j++) $r=hot(3,$flag);$out[]=$r;
}
echo json_encode([$full,$out]),"\n";
'''
    p = php_script(tmp_path, code, mode, ["opcache.memory_consumption=8",
                   "opcache.interned_strings_buffer=0", "opcache.jit_max_root_traces=128",
                   "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [True, [[9, 13], [-1, -1], [9, 13], [-1, -1]]]
    assert p.stderr == ""


@pytest.mark.parametrize("reserve", [128, 512, 1024, 2048, 4096, 8192])
@pytest.mark.parametrize("phase", ["root", "side"])
@pytest.mark.parametrize("shape", ["locals", "constants", "guards"])
def test_trace_metadata_allocation_with_only_a_small_shared_memory_remainder(tmp_path, reserve, phase, shape):
    definitions = "".join(f"$v{i}={i}.5;" if shape == "constants" and i < 20
                          else f"$v{i}=$x+{i};" for i in range(40))
    returned = ",".join(f"$v{i}" for i in range(40))
    guards = "".join(f"++$v{i};if($v{i}<0)return [];" for i in range(20, 40)) if shape == "guards" else ""
    code = f'''
function hot(int $x,$flag) {{{definitions}
    if($flag) return [{returned},1];
    {guards}
    return [{returned},2];
}}
'''
    if phase == "side":
        code += "for($j=0;$j<80;$j++) hot(3,true);\n"
    code += f'''
for($i=0;$i<512;$i++) {{
    $s=opcache_get_status(false);$free=$s['memory_usage']['free_memory'];
    if($s['cache_full'] || $free<={reserve + 1024}) break;
    $size=max(1,min(65536,$free-{reserve + 2048}));
    $path=__DIR__.'/fill'.$i.'.php';
    file_put_contents($path,"<?php return '".$i.str_repeat('x',$size)."';");
    opcache_compile_file($path);
}}
$out=[];foreach([true,false,true,false] as $flag) {{
    for($j=0;$j<80;$j++) $r=hot(3,$flag);$out[]=$r;
}}
echo json_encode($out),"\\n";
'''
    p = php_script(tmp_path, code, "tracing", ["opcache.memory_consumption=8",
                   "opcache.interned_strings_buffer=0", "opcache.jit_max_root_traces=128",
                   "opcache.jit_hot_func=1", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.returncode == 0, p.stderr
    values = [i + 0.5 if shape == "constants" and i < 20 else i + 3 for i in range(40)]
    side_values = [v + 1 if shape == "guards" and i >= 20 else v for i, v in enumerate(values)]
    assert json.loads(p.stdout) == [values + [1], side_values + [2], values + [1], side_values + [2]]
    assert p.stderr == ""
