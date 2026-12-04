import json
import operator

import pytest

from test_r10_property_guards import run_php


def php_op(a, b, operation):
    result = operation(a, b)
    if isinstance(a, float) or isinstance(b, float) or not -(2**63) <= result < 2**63:
        return operation(float(a), float(b))
    return result


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_bounded_nonoverflowing_operands_produce_overflowing_results(run_cli, tmp_path, mode, opt):
    maximum, minimum = 2**63-1, -(2**63)
    sources = [
        ("PHP_INT_MIN+($seed&3)", lambda n: minimum+(n&3)),
        ("PHP_INT_MAX-($seed&3)", lambda n: maximum-(n&3)),
        ("($seed&3)-5", lambda n: (n&3)-5),
        ("($seed&3)+1", lambda n: (n&3)+1),
    ]
    definitions = []
    calls = ["$out=[];"]
    expected = []
    for a, (left, left_value) in enumerate(sources):
        for b, (right, right_value) in enumerate(sources):
            for symbol, operation in [("+", operator.add), ("-", operator.sub), ("*", operator.mul)]:
                for compound in [False, True]:
                    name = f"range_{len(definitions)}"
                    body = f"$x{symbol}=$y;return $x;" if compound else f"return $x{symbol}$y;"
                    definitions.append(f"function {name}(int $seed){{$x={left};$y={right};{body}}}")
                    for seed in [0, 1, 3]:
                        calls.append(f"for($i=0;$i<25;$i++)$r={name}({seed});$out[]=$r;")
                        expected.append(php_op(left_value(seed), right_value(seed), operation))
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0", "opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""
