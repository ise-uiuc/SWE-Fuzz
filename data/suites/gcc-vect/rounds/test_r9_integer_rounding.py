"""Integer-result math builtins exercise packed vector call arguments."""

import pytest

from test_r1_vectorizer import compile_c


def rounding_source():
    functions = []
    for typ, suffix, tag in [("double", "", "d"), ("float", "f", "f")]:
        for operation in ("ifloor", "iceil", "iround", "irint"):
            for width in (1, 2, 3, 4, 8):
                for bb in (False, True):
                    body = "".join(
                        f"d[{j if bb else f'{width}*i+{j}'}]="
                        f"__builtin_{operation}{suffix}(a[{j if bb else f'{width}*i+{j}'}]);"
                        for j in range(width))
                    if not bb:
                        body = "for(int i=0;i<n;i++){" + body + "}"
                    functions.append(
                        f"void {operation}_{tag}_{width}_{int(bb)}(int *restrict d,"
                        f"const {typ} *restrict a,int n){{{body}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=nehalem",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-m32", "-march=haswell", "-mfpmath=sse"),
])
def test_packed_integer_rounding_calls(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(
        run_cli, tmp_path, rounding_source(),
        (*flags, "-fno-math-errno", "-fno-trapping-math"))
    assert "ifloor_d_1_0:" in assembly
    assert "iround_f_8_1:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp
    loop = vect.split(";; Function ifloor_d_1_0 ", 1)[1].split(";; Function ", 1)[0]
    assert "vectorized 1 loops in function" in loop
    assert "transform call." in loop
