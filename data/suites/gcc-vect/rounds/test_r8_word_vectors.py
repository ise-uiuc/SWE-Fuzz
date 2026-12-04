"""Integer vectorization using scalar word modes when SIMD is disabled."""

import pytest

from test_r1_vectorizer import compile_c


def word_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"),
                     ("unsigned", "i")]:
        for name, expr in [("add", "a[POS]+b[POS]"),
                           ("sub", "a[POS]-b[POS]"),
                           ("neg", "-a[POS]"),
                           ("xor", "a[POS]^b[POS]"),
                           ("and", "a[POS]&b[POS]"),
                           ("or", "a[POS]|b[POS]"),
                           ("not", "~a[POS]")]:
            for width in (1, 2, 4, 8, 16):
                for bb in (False, True):
                    body = "".join(
                        f"d[{j if bb else str(width)+'*i+'+str(j)}]="
                        + expr.replace("POS", str(j) if bb else f"{width}*i+{j}")
                        + ";" for j in range(width))
                    if not bb:
                        body = "for(int i=0;i<n;i++){" + body + "}"
                    functions.append(
                        f"void word_{tag}_{name}_{width}_{int(bb)}({typ} *restrict d,"
                        f"const {typ} *restrict a,const {typ} *restrict b,int n){{{body}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("abi", ["-m64", "-m32"])
def test_scalar_word_vector_operations(run_cli, tmp_path, abi):
    _, assembly, vect, slp = compile_c(
        run_cli, tmp_path, word_source(),
        (abi, "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
         "-fno-tree-loop-distribute-patterns",
         "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    assert "word_b_sub_16_0:" in assembly
    assert "proceeding using word mode." in vect + slp
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp
