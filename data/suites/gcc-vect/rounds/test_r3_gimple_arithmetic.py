"""Use cc1's documented -fgimple C frontend for rounded division idioms."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def division_source():
    functions = []
    for typ, tag, size in [("int", "i", 4), ("unsigned", "u", 4),
                           ("long long", "l", 8)]:
        for opname in ("FLOOR_DIV", "CEIL_DIV", "ROUND_DIV", "EXACT_DIV",
                       "FLOOR_MOD", "CEIL_MOD", "ROUND_MOD"):
            for divisor in (2, 3, 7, 8, -7, -8):
                if tag == "u" and divisor < 0:
                    continue
                key = str(divisor).replace("-", "neg")
                literal = str(divisor) + ("U" if tag == "u" else "LL" if tag == "l" else "")
                functions.append(f"""
__GIMPLE void {opname.lower()}_{tag}_{key}({typ} *restrict d,
                                         const {typ} *restrict a, int n)
{{
  int i;
  unsigned long off;
  const {typ} *ap;
  {typ} *dp;
  {typ} value;
  {typ} result;
  {typ} denom;
  i = 0;
  denom = {literal};
  goto test;
body:
  off = (unsigned long) i;
  off = off * {size}UL;
  ap = a + off;
  value = *ap;
  result = value __{opname} denom;
  dp = d + off;
  *dp = result;
  i = i + 1;
test:
  if (i < n) goto body; else goto done;
done:
  return;
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_gimple_rounded_division(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, division_source(),
        ("-fgimple", *flags, "-fno-tree-loop-distribute-patterns",
         "--param=vect-partial-vector-usage=0"))
    assert "floor_div_i_7:" in assembly
    assert "round_mod_l_neg7:" in assembly
    assert "vect_recog_divmod_pattern: detected" in vect
    assert "LOOP VECTORIZED" in vect


def test_gimple_division_results(run_cli, tmp_path):
    """Check the rounding rules in both the vector body and scalar tails."""
    _, _, vect, _ = compile_c(
        run_cli, tmp_path, division_source(),
        ("-fgimple", "-march=x86-64", "-fPIC",
         "--param=vect-partial-vector-usage=0"))
    assert "LOOP VECTORIZED" in vect
    library = tmp_path / "division.so"
    linked = subprocess.run(
        ["/usr/bin/gcc", "-shared", "-fPIC", str(tmp_path / "output.s"),
         "-o", str(library)], capture_output=True, text=True, timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    integer = ctypes.c_int
    source_values = [((i*19) % 127)-63 for i in range(80)]
    source = (integer * 80)(*source_values)
    for denominator, key in [(7, "7"), (-7, "neg7"), (8, "8")]:
        for operation in ("floor", "ceil", "round"):
            for remainder in (False, True):
                name = f"{operation}_{'mod' if remainder else 'div'}_i_{key}"
                fn = getattr(lib, name)
                fn.argtypes = [ctypes.POINTER(integer), ctypes.POINTER(integer), integer]
                fn.restype = None
                for count in (0, 1, 3, 4, 7, 16, 31, 65):
                    output = (integer * 80)(*([123456] * 80))
                    fn(output, source, count)
                    expected = []
                    for x in source_values[:count]:
                        if operation == "floor":
                            quotient = x // denominator
                        elif operation == "ceil":
                            quotient = -((-x) // denominator)
                        else:
                            quotient = (abs(x) + abs(denominator)//2) // abs(denominator)
                            if (x < 0) != (denominator < 0):
                                quotient = -quotient
                        expected.append(x-denominator*quotient if remainder else quotient)
                    assert list(output) == expected + [123456]*(80-count), (name, count)
