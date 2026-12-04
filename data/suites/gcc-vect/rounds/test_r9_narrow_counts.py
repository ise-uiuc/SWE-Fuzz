"""64-bit count builtins whose actual result is a 32-bit integer."""

import pytest

from test_r1_vectorizer import compile_c


def narrow_count_source():
    functions = []
    for op in ("popcount", "clz", "ctz", "ffs", "clrsb"):
        for width in (1, 2, 3, 4, 8):
            for bb in (False, True):
                body = "".join(
                    f"d[{j if bb else f'{width}*i+{j}'}]="
                    f"__builtin_{op}ll(a[{j if bb else f'{width}*i+{j}'}]);"
                    for j in range(width))
                if not bb:
                    body = "for(int i=0;i<n;i++){" + body + "}"
                functions.append(f"void narrow_{op}_{width}_{int(bb)}(int *restrict d,"
                                 f"const unsigned long long *restrict a,int n){{{body}}}")
        functions.append(f"int reduce_{op}(const unsigned long long *a,int n)"
                         f"{{int s=13;for(int i=0;i<n;i++)s+=__builtin_{op}ll(a[i]);return s;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=256"),
    ("-march=diamondrapids", "-mprefer-vector-width=512"),
])
def test_narrow_count_call_results(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, narrow_count_source(), flags)
    section = vect.split(";; Function narrow_popcount_1_0 ", 1)[1].split(";; Function ", 1)[0]
    assert "LOOP VECTORIZED" in section
    assert "transform call." in section
    assert "Basic block will be vectorized" in slp
    assert "vpopcntq" in assembly

