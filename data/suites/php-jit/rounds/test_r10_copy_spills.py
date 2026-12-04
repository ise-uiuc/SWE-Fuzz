import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "function"])
@pytest.mark.parametrize("count", [32, 80])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("memory", [False, True])
@pytest.mark.parametrize("kind", ["branch", "method"])
@pytest.mark.parametrize("overwrite", [False, True])
def test_copied_parameters_live_across_polymorphic_method_exit(run_cli, tmp_path, mode, count, floating, memory, kind, overwrite):
    type_name = "float" if floating else "int"
    signature = ",".join(f"{type_name} $p{j}" for j in range(count)) + (",$flag" if kind == "branch" else ",$o")
    keep = "$seen=[" + ",".join(f"$p{j}" for j in range(count)) + "];" if memory else ""
    copies = "".join(f"$v{j}=$p{j};" for j in range(count))
    if overwrite:
        copies += "".join(f"$p{j}=0;" for j in range(count))
    # Copying a value from a different PHP variable slot can prevent the
    # backend from using that slot as its spill destination.
    expression = "($flag?1:2)" if kind == "branch" else "$o->value()"
    values = [j + 0.25 if floating else j + 1 for j in range(count)]
    for j in reversed(range(count)):
        expression = f"($v{j}-({expression}))"
    args = ",".join(str(v) for v in values)
    receivers = "[true,false,true,false] as $flag" if kind == "branch" else "[new A,new B,new A,new B] as $o"
    receiver = "$flag" if kind == "branch" else "$o"
    code = ("class A {public function value(){return 1;}}\n"
            "class B {public function value(){return 2;}}\n"
            f"function work({signature}){{{keep}{copies}return {expression};}}\n"
            f"$out=[];foreach({receivers}){{"
            f"for($i=0;$i<50;$i++)$r=work({args},{receiver});$out[]=$r;}}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    expected = []
    for target in [1, 2, 1, 2]:
        for value in reversed(values):
            target = value - target
        expected.append(target)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""
