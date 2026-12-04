import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("count", [29, 30, 31, 40])
def test_sequential_calls_at_trace_function_limit(run_cli, tmp_path, mode, count):
    # The trace SSA builder has a fixed limit of 30 distinct functions.
    definitions = [f"function leaf{j}(int $x) {{return $x+{j+1};}}" for j in range(count)]
    body = "".join(f"$x=leaf{j}($x);" for j in range(count))
    code = "\n".join(definitions) + f"\nfunction work(int $x) {{{body}return $x;}}\n"
    code += 'for($i=0;$i<40;$i++)$r=work(3);echo $r,"\\n";'
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{3 + count*(count+1)//2}\n"
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("hot_return", [0, 1])
def test_tail_returns_with_defaults_extra_args_and_mutable_targets(run_cli, tmp_path, mode, hot_return):
    code = r'''
function a($x=3){return $x+1;}
function b($x=3,$y=2){return a($x+$y);}
function c($x=3){return b($x);}
function d($x=3){return c($x);}
function e($x=3){return d($x);}
function f($x=3){return e($x);}
function extra($x){return [func_num_args(),func_get_args(),$x];}
function driver($f,$x){return $f($x);}
$out=[];
for($i=0;$i<100;$i++)$r=f();$out[]=$r;
for($i=0;$i<100;$i++)$r=f(7);$out[]=$r;
for($i=0;$i<100;$i++)$r=extra(3,'text',[5]);$out[]=$r;
foreach(['a','b','extra']as $target){
    for($i=0;$i<100;$i++)$r=driver($target,3);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_func=0", "opcache.jit_hot_loop=0",
                      f"opcache.jit_hot_return={hot_return}", "opcache.jit_max_recursive_returns=3",
                      "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [6, 10, [3, [3, "text", [5]], 3], 4, 6, [1, [3], 3]]
    assert result.stderr == ""
