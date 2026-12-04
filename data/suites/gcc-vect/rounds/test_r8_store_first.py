"""Dependence distances bound vectorization of store-first load windows."""

import pytest

from test_r1_vectorizer import compile_c


def store_first_source():
    functions = []
    for typ, tag in [("int", "i"), ("unsigned char", "b"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            for distance in (1, 2, 4):
                body = f"a[i]=b[i]+1;"
                body += "".join(
                    f"out[{width}*i+{j}]=a[i+{j+distance}]+{j+1};"
                    for j in range(width))
                functions.append(
                    f"void store_first_{tag}_{width}_{distance}({typ} *restrict a,"
                    f"{typ} *restrict out,const {typ} *restrict b,int n)"
                    "{for(int i=0;i<n;i++){"+body+"}}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_store_first_dependence_distance(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, store_first_source(),
        ("-march="+target, "-fno-tree-loop-distribute-patterns",
         "-fno-tree-loop-distribution"))
    assert "store_first_i_4_1:" in assembly
    assert "dependence distance  = 1." in vect
    assert "not vectorized, possible dependence between data-refs" in vect
    assert "dependence distance >= VF." in vect
    assert "LOOP VECTORIZED" in vect
