import json
import operator

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function", "1203", "1105"])
@pytest.mark.parametrize("reference", [False, True])
def test_arithmetic_guards_on_null_boolean_and_numeric_string_domains(run_cli, tmp_path, mode, reference):
    literals = ["null", "false", "true", "3", "2.5", "'4'", "'1.5'"]
    numbers = [0, 0, 1, 3, 2.5, 4, 1.5]
    operations = [("+", operator.add), ("-", operator.sub), ("*", operator.mul)]
    definitions = []
    calls = ["$out=[];"]
    expected = []
    for j, (symbol, operation) in enumerate(operations):
        for a, left in enumerate(literals):
            for b, right in enumerate(literals):
                for compound in [False, True]:
                    name = f"work_{j}_{a}_{b}_{int(compound)}"
                    body = f"$x{symbol}=$y;return $x;" if compound else f"return $x{symbol}$y;"
                    sig = "&$x,&$y" if reference else "$x,$y"
                    definitions.append(f"function {name}({sig}) {{{body}}}")
                    calls.append(f"for($i=0;$i<35;$i++){{$x={left};$y={right};$r={name}($x,$y);}}$out[]=$r;")
                    expected.append(operation(numbers[a], numbers[b]))
    # Array union follows a separate ADD lowering path.
    definitions += ["function union_values($x,$y){return $x+$y;}",
                    "function union_compound($x,$y){$x+=$y;return $x;}"]
    calls += ["for($i=0;$i<50;$i++){$a=union_values([2],[9,4]);$b=union_compound(['x'=>2],['x'=>9,'y'=>4]);}",
              "$out[]=$a;$out[]=$b;", 'echo json_encode($out),"\\n";']
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected + [[2, 4], {"x": 2, "y": 4}]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function", "1203", "1105"])
@pytest.mark.parametrize("reference", [False, True])
def test_integer_operations_on_boolean_null_float_and_numeric_strings(run_cli, tmp_path, mode, reference):
    literals = ["null", "false", "true", "13", "13.0", "'13'"]
    numbers = [0, 0, 1, 13, 13, 13]
    definitions = []
    calls = ["$out=[];"]
    expected = []
    for symbol, operation in [("|", operator.or_), ("&", operator.and_), ("^", operator.xor),
                               ("<<", operator.lshift), (">>", operator.rshift), ("%", operator.mod)]:
        for left, x in zip(literals, numbers):
            for right, y in [("true", 1), ("2", 2), ("2.0", 2), ("'2'", 2)]:
                for compound in [False, True]:
                    name = f"integer_{len(expected)}"
                    body = f"$x{symbol}=$y;return $x;" if compound else f"return $x{symbol}$y;"
                    sig = "&$x,&$y" if reference else "$x,$y"
                    definitions.append(f"function {name}({sig}) {{{body}}}")
                    calls.append(f"for($i=0;$i<35;$i++){{$x={left};$y={right};$r={name}($x,$y);}}$out[]=$r;")
                    if symbol in ("|", "&", "^") and left.startswith("'") and right.startswith("'"):
                        # PHP applies these operators bytewise when both operands are strings.
                        raw = bytes(operation(a, b) for a, b in zip(b"13", b"2"))
                        if symbol == "|":
                            raw += b"3"
                        expected.append(raw.decode("ascii"))
                    else:
                        expected.append(operation(x, y))
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""
