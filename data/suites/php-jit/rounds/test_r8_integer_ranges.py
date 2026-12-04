import json
import operator

import pytest

from test_r1_workloads import php_script


def php_numeric_operation(a, b, operation):
    if isinstance(a, float) or isinstance(b, float):
        return operation(float(a), float(b))
    result = operation(a, b)
    return result if -(2**63) <= result < 2**63 else operation(float(a), float(b))


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1105", "1203", "1215"])
def test_bounded_operands_with_overflow_and_underflow_inferred_ranges(tmp_path, mode):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    seeds = [0, 3, 7, 0]
    sources = [
        ("(PHP_INT_MAX-4)+($seed&7)", lambda s: php_numeric_operation(2**63-5, s & 7, operator.add)),
        ("(PHP_INT_MIN+4)-($seed&7)", lambda s: php_numeric_operation(-(2**63)+4, s & 7, operator.sub)),
        ("($seed&7)-4", lambda s: (s & 7)-4),
        ("($seed&7)+1", lambda s: (s & 7)+1),
    ]
    operations = [("+", operator.add), ("-", operator.sub), ("*", operator.mul)]
    for j, (source, evaluate) in enumerate(sources):
        for k, (op, operation) in enumerate(operations):
            for compound in [False, True]:
                name = f"range_{j}_{k}_{int(compound)}"
                body = f"$x {op}= $y;return $x;" if compound else f"return $x {op} $y;"
                definitions.append(f"function {name}(int $seed) {{$x={source};$y=($seed&3)-1;{body}}}")
                for seed in seeds:
                    calls.append(f"for($i=0;$i<70;$i++) $r={name}({seed});$out[]=$r;")
                    expected.append(php_numeric_operation(evaluate(seed), (seed & 3)-1, operation))
        for op, operation in [("++", operator.add), ("--", operator.sub)]:
            name = f"step_{j}_{int(op=='++')}"
            definitions.append(f"function {name}(int $seed) {{$x={source};{op}$x;return $x;}}")
            for seed in seeds:
                calls.append(f"for($i=0;$i<70;$i++) $r={name}({seed});$out[]=$r;")
                expected.append(php_numeric_operation(evaluate(seed), 1, operation))
    calls.append('echo json_encode($out),"\\n";')
    p = php_script(tmp_path, "\n".join(definitions + calls), mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
