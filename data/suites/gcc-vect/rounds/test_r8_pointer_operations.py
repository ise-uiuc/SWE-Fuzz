"""Vectorize pointer addition, pointer differences, and pointer inductions."""

import pytest

from test_r1_vectorizer import compile_c


def pointer_source():
    functions = []
    for typ, tag in [("char", "b"), ("int", "i"), ("double", "d")]:
        for width in (1, 2, 3, 4, 8):
            for kind in ("difference", "addition", "induction", "select"):
                body = []
                for j in range(width):
                    pos = f"{width}*i+{j}"
                    if kind == "difference":
                        body.append(f"d[{pos}]=a[{pos}]-b[{pos}];")
                    elif kind == "addition":
                        body.append(f"out[{pos}]=a[{pos}]+offset[{pos}];")
                    elif kind == "select":
                        body.append(f"out[{pos}]=offset[{pos}]>0?a[{pos}]:b[{pos}];")
                    else:
                        body.append(f"out[{pos}]=base+{pos}*step;")
                functions.append(
                    f"void ptr_{tag}_{width}_{kind}(long *restrict d,{typ} **restrict out,"
                    f"{typ} *const *restrict a,{typ} *const *restrict b,"
                    f"const long *restrict offset,{typ} *base,long step,int n)"
                    "{for(int i=0;i<n;i++){" + "".join(body) + "}}")
        functions.append(
            f"void ptr_live_{tag}({typ} **restrict out,{typ} *base,long step,int n)"
            f"{{{typ} *p=base;for(int i=0;i<n;i++,p+=step)out[i]=p;out[n]=p;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-m32", "-march=haswell"),
])
def test_pointer_vector_operations(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, pointer_source(),
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "ptr_i_4_difference:" in assembly
    assert "ptr_live_d:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "transform binary/unary operation." in vect
    assert "transform induction phi." in vect
