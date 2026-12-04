"""Fixed matrix strides expose outer-loop induction and mixed-type checks."""

import pytest

from test_r1_vectorizer import compile_c


def outer_source():
    functions = []
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d")]:
        for initial in ("start", "start+i"):
            for name, update in [("step", "x+=step"), ("constant", "x+=3"),
                                 ("multiply", "x*=3"), ("negate", "x=-x")]:
                for live in (False, True):
                    key = f"{tag}_{int('i' in initial)}_{name}_{int(live)}"
                    tail = "d[128][i]=x;" if live else ""
                    functions.append(f"void matrix_{key}({typ} (*restrict d)[128],const {typ} (*restrict a)[128],int n,int m,{typ} start,{typ} step){{for(int i=0;i<n;i++){{{typ} x={initial};for(int j=0;j<m;j++){{d[j][i]=a[j][i]+x;{update};}}{tail}}}}}")
        functions.append(f"void reductions_{tag}({typ} *restrict d,const {typ} (*restrict a)[128],int n,int m){{for(int i=0;i<n;i++){{{typ} s=1,t=2;for(int j=0;j<m;j++){{s+=a[j][i];t*=a[j][i]+1;}}d[2*i]=s;d[2*i+1]=t;}}}}")
    for source, stag in [("short", "h"), ("char", "b"), ("double", "d")]:
        functions.append(f"void mixed_{stag}(float (*restrict d)[128],const {source} (*restrict a)[128],int n,int m){{for(int i=0;i<n;i++)for(int j=0;j<m;j++)d[j][i]=a[j][i]+3;}}")
    functions.append(r"""
void matrix_invariant(int (*restrict d)[128],const int (*restrict a)[128],int n,int m) {
  for(int i=0;i<n;i++)for(int j=0;j<m;j++)d[j][i]=a[j][i]+a[0][i];
}
void outer_bool(_Bool *restrict d,const unsigned short (*restrict a)[128],int n,int m) {
  for(int i=0;i<n;i++){_Bool s=1;for(int j=0;j<m;j++)s&=a[j][i]>2;d[i]=s;}
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_outer_matrix_inductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, outer_source(),
        (*flags, "-ffast-math", "-g", "-fno-loop-interchange",
         "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "matrix_i_1_step_1:" in assembly
    assert ".debug_info" in assembly
    assert "OUTER LOOP VECTORIZED" in vect
