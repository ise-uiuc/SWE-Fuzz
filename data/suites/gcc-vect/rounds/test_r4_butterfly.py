"""SLP permutations sharing multiplication operands across plus/minus lanes."""

import pytest

from test_r1_vectorizer import compile_c


def butterfly_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("float", "f"), ("double", "d")]:
        for width in (4, 8, 16):
            for kind in ("distinct", "repeat", "partial", "swap"):
                body = []
                for j in range(width//2):
                    ix = 2*j if kind != "repeat" else 2*(j%2)
                    body.append(f"{typ} x{j}=a[{width}*i+{ix}]*b[{width}*i+{ix}];")
                    expr = f"a[{width}*i+{ix+1}]*b[{width}*i+{ix+1}]"
                    if kind == "partial" and j == 0:
                        expr = "k"
                    body.append(f"{typ} y{j}={expr};")
                    body.append(f"d[{width}*i+{2*j}]=x{j}+y{j};")
                    body.append(f"d[{width}*i+{2*j+1}]={'y'+str(j)+'-x'+str(j) if kind == 'swap' else 'x'+str(j)+'-y'+str(j)};")
                functions.append(f"void butterfly_{tag}_{width}_{kind}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n,{typ} k){{for(int i=0;i<n;i++){{{''.join(body)}}}}}")
                if kind == "distinct":
                    bb = ''.join(body).replace(f"{width}*i+", "")
                    functions.append(f"void bb_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b){{{bb}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_shared_butterfly_operands(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(
        run_cli, tmp_path, butterfly_source(),
        (*flags, "-ffast-math", "-ffp-contract=off", "-fno-tree-reassoc"))
    assert "butterfly_u_4_distinct:" in assembly
    assert "Replace two_operators operands:" in vect
    assert "Replace two_operators operands:" in slp
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp
