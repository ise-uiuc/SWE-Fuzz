"""SLP discovery from scalar extracts of existing vectors and mixed roots."""

import pytest

from test_r1_vectorizer import compile_c


def lane_source():
    functions = []
    for typ, tag, size in [("int", "i", 4), ("short", "h", 2),
                           ("unsigned char", "b", 1), ("float", "f", 4),
                           ("double", "d", 8)]:
        for nlanes in (4, 8, 16):
            vt = f"v_{tag}_{nlanes}"
            functions.append(f"typedef {typ} {vt} __attribute__((vector_size({size*nlanes}))); ")
            for width in (2, 3, 4, 8):
                for pattern in ("reverse", "repeat", "stride", "blend", "cast"):
                    body = []
                    for j in range(width):
                        index = (nlanes-1-j) % nlanes if pattern == "reverse" else (j//2 if pattern == "repeat" else (2*j+1 if pattern == "stride" else j)) % nlanes
                        src = "y" if pattern == "blend" and j%2 else "x"
                        expr = f"{src}[{index}]"
                        if pattern == "cast":
                            expr = f"(int){expr}"
                        body.append(f"d[{j}]={expr}+a[{j}];")
                    functions.append(f"void lanes_{tag}_{nlanes}_{width}_{pattern}({typ} *restrict d,const {typ} *restrict a,{vt} x,{vt} y){{{''.join(body)}}}")
            for op, name in [("+", "sum"), ("*", "prod")]:
                expr = op.join(f"x[{j}]+a[{j}]" if op == "+" else f"(x[{j}]+a[{j}])" for j in range(nlanes))
                functions.append(f"{typ} red_{tag}_{nlanes}_{name}({vt} x,const {typ} *a){{return {expr};}}")
    functions.append(r"""
typedef int v4i __attribute__((vector_size(16)));
typedef unsigned v4u __attribute__((vector_size(16)));
void pun_lanes(int *restrict d,const int *restrict a,v4u x) {
  v4i y=(v4i)x;
  d[0]=y[2]+a[0];d[1]=y[0]+a[1];d[2]=y[3]+a[2];d[3]=y[1]+a[3];
}
v4i roots(v4i x,const int *a,int k) {
  v4i y={a[0]+x[3],a[1]+x[2],a[2]+x[1],a[3]+x[0]};
  y[2]+=k;return y;
}
void mismatched_roots(int *restrict d,const int *restrict a,int k) {
  int x=a[0]+1,y=a[1]+2,z=a[2]+3,w=a[3]+4;
  d[0]=x;d[1]=y;d[2]=z;d[3]=w;d[k]=x+y+z+w;
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-mprefer-vector-width=128"),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_slp_vector_lane_extracts(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(
        run_cli, tmp_path, lane_source(),
        (*flags, "-Wno-psabi", "-ffast-math", "-fno-tree-loop-vectorize"))
    assert "pun_lanes:" in assembly
    assert "Basic block will be vectorized" in slp
    assert "BIT_FIELD_REF" in slp
    assert "vectorizing permutation" in slp
