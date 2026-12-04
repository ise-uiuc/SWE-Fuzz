"""SLP load CSE must respect distances and the order of grouped writes."""

import pytest

from test_r1_vectorizer import compile_c


def dependence_source():
    functions = []
    for typ, tag in [("int", "i"), ("unsigned char", "b"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            for distance in (1, 2, 4, 8):
                for layout in ("forward", "backward", "overlap", "repeat"):
                    body = []
                    for j in range(width):
                        pos = f"{width}*i+{j}"
                        src = f"{width}*i+{j}+{distance}"
                        if layout == "backward":
                            src = f"{width}*i+{j}-{distance}"
                        if layout == "overlap":
                            pos = f"i+{j}"
                            src = f"i+{j}+{distance}"
                        if layout == "repeat":
                            src = f"{width}*i+{j//2}+{distance}"
                        body.append(f"b[{pos}]=a[{src}]+{j+1};a[{pos}]=b[{pos}]+3;")
                    functions.append(
                        f"void dep_{tag}_{width}_{distance}_{layout}({typ} *a,"
                        f"{typ} *restrict b,int n){{for(int i=16;i<n;i++){{"
                        + "".join(body) + "}}")
    functions.append(r"""
void interleaved_read_write(int *a,int *p,int *restrict out,int n) {
 for(int i=0;i<n;i++) {
  int x=a[2*i], y=a[2*i+1];
  a[2*i]=x+1; a[2*i+1]=y+1;
  *p=x+y;
  out[2*i]=a[2*i]+x;out[2*i+1]=a[2*i+1]+y;
 }
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_grouped_memory_dependence_distances(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, dependence_source(),
        (*flags, "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-distribution",
         "-fno-tree-pre", "-fno-tree-fre"))
    assert "dep_i_4_1_forward:" in assembly
    assert "dependence distance negative." in vect
    assert "Detected interleaving load" in vect
    assert "READ_WRITE dependence in interleaving." in vect
    assert "LOOP VECTORIZED" in vect
