import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"),
                                      ("tracing", "0"), ("1253", "0x7FFEBFFF")])
def test_loop_backedge_values_from_increment_results_and_left_operands(tmp_path, mode, opt):
    cases = [
        ("$x=++$y;", [78, 13, 13]),
        ("$x=$y++;", [67, 12, 13]),
        ("$x=--$y;", [-54, -11, -11]),
        ("$x=$y--;", [-43, -10, -11]),
        ("$x=$y+$x;", [144, 25, 2]),
        ("$x=$y-$x;", [12, 1, 2]),
        ("$x=$y*$x;", [4095, 4096, 2]),
        ("$x='2'+$x;", [144, 25, 2]),
        ("$x='2'-$x;", [12, 1, 2]),
        ("$x='2'*$x;", [4095, 4096, 2]),
        ("$x=2.0+$x;", [144, 25, 2]),
        ("$x+= $y;", [144, 25, "2"]),
        ("$x=$x+$y;", [144, 25, "2"]),
    ]
    functions = []
    calls = ["$out=[];"]
    expected = []
    for index, (update, result) in enumerate(cases):
        for reference in [False, True]:
            name = f"phi{index}_{int(reference)}"
            functions.append(f"function {name}($x,{'&' if reference else ''}$y) {{"
                             "$s=0;$i=0;do {if(!is_int($x)) $x=(int)$x;"
                             f"$s+=$x;{update}"
                             "}while(++$i<12);return [$s,$x,$y];}")
            initial = "'2'" if index >= 11 else "1" if index < 4 else "2"
            calls.append(f"for($j=0;$j<60;$j++) {{$y={initial};$r={name}(1,$y);}}$out[]=$r;")
            expected.append(result)
    p = php_script(tmp_path, "\n".join(functions + calls) +
                   '\necho json_encode($out),"\\n";', mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("tracing", "0")])
def test_increment_result_phi_with_reloaded_mixed_input(tmp_path, mode, opt):
    functions = []
    calls = ["$out=[];"]
    for index, expression in enumerate(["++$y", "$y++", "--$y", "$y--"]):
        functions.append(f"function reload{index}($seed) {{"
                         "$i=0;$x=1;$sum=0;do {if(!is_int($x)) $x=(int)$x;"
                         f"$sum+=$x;$y=$seed;$x={expression};"
                         "}while(++$i<12);return [$sum,$x,$y];}")
        calls.append(f"foreach([2,2.0,'2'] as $seed) {{"
                     f"for($j=0;$j<60;$j++) $r=reload{index}($seed);$out[]=$r;}}")
    p = php_script(tmp_path, "\n".join(functions + calls) +
                   '\necho json_encode($out),"\\n";', mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    # Post updates return the original value, preserving a numeric string.
    assert json.loads(p.stdout) == ([[34, 3, 3]]*3 +
                                  [[23, 2, 3], [23, 2, 3], [23, "2", 3]] +
                                  [[12, 1, 1]]*3 +
                                  [[23, 2, 1], [23, 2, 1], [23, "2", 1]])
    assert p.stderr == ""
