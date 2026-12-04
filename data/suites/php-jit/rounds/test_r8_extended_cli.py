import json

import pytest


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "1253", "1105"])
@pytest.mark.parametrize("extended", [False, True])
def test_extended_info_and_ticks_preserve_nested_call_arguments(run_cli, tmp_path, mode, extended):
    code = r'''<?php
declare(ticks=1);
function leaf($x) {return $x+1;}
function combine($a,$b) {return [$a+$b,func_num_args()];}
function work($x) {
    $y=leaf($x);
    return combine(leaf($y),leaf($x));
}
$out=[];
for($i=0;$i<80;$i++) $r=work(3);
echo json_encode($r),"\n";
'''
    script = tmp_path / "extended.php"
    script.write_text(code)
    args = ["-n"] + (["-e"] if extended else [])
    for option in ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                   "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                   "opcache.jit_hot_func=1", "opcache.jit_hot_loop=1",
                   "opcache.jit_hot_return=1", "opcache.optimization_level=0",
                   "display_errors=stderr", "log_errors=0"]:
        args += ["-d", option]
    p = run_cli(*args, str(script), cwd=tmp_path)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [9, 2]
    assert p.stderr == ""
