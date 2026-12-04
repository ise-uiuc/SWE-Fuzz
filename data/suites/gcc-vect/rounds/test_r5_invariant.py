"""Keep invariant memory references until vectorizer analysis and hoisting."""

import pytest

from test_r1_vectorizer import compile_c


def invariant_source():
    functions = []
    for typ, tag in [("int", "i"), ("short", "h"), ("double", "d"),
                     ("unsigned _BitInt(15)", "p")]:
        for width in (1, 2, 3, 4, 8):
            for variant in ("uniform", "distinct", "alias", "conditional"):
                qual = "" if variant == "alias" else "restrict"
                body = "".join(
                    f"d[{width}*i+{j}]=a[{width}*i+{j}]+b[{0 if variant == 'uniform' else j}];"
                    for j in range(width))
                if variant == "conditional":
                    body = "if(a[i]<0)break;" + body
                functions.append(f"void inv_{tag}_{width}_{variant}({typ} *{qual} d,const {typ} *{qual} a,const {typ} *{qual} b,int n){{for(int i=0;i<n;i++){{{body}}}}}")
    functions.append("int known[1024]; void known_invariant(int *restrict d,const int *restrict b,int n){for(int i=0;i<n;i++){if(known[i]<0)break;d[2*i]=known[i]+b[0];d[2*i+1]=known[i]+b[1];}}")
    for typ, tag in [("unsigned _BitInt(15)", "up"), ("signed _BitInt(15)", "sp"),
                     ("_Bool", "bool")]:
        for width in (1, 2, 4):
            body = "".join(f"d[{width}*i+{j}]=a[{width}*i+{j}]&b[{j}];"
                           for j in range(width))
            functions.append(f"void padded_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n){{for(int i=0;i<n;i++){{{body}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=core2", "-mtune=atom"),
])
def test_invariant_load_construction(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, invariant_source(),
        (*flags, "-fno-tree-loop-im", "-fno-tree-pre", "-fno-tree-fre",
         "-fno-tree-loop-distribute-patterns"))
    assert "inv_i_8_distinct:" in assembly
    assert "padded_sp_4:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "hoisting out of the vectorized loop:" in vect
    assert "versioning for alias required" in vect
