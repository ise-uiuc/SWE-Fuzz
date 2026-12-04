"""OpenMP scans with multiple lists, wider modes and user combiners."""

import pytest

from test_r1_vectorizer import compile_c


def scan_source(word_vectors=False, simdlen=None):
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("long long", "l"),
                     ("float", "f"), ("double", "d")]:
        if word_vectors and tag in ("f", "d"):
            continue
        for kind in ("inclusive", "exclusive"):
            for op, init, step in [("+", "7", "s+=a[i]"),
                                   ("min", "99", "s=s<a[i]?s:a[i]"),
                                   ("*", "1", "s*=a[i]")]:
                body = f"{step};\n#pragma omp scan inclusive(s)\nd[i]=s;" if kind == "inclusive" else f"d[i]=s;\n#pragma omp scan exclusive(s)\n{step};"
                functions.append(f"{typ} scan_{tag}_{kind}_{op.replace('+','add').replace('*','mul')}({typ} *restrict d,const {typ} *restrict a,int n){{{typ} s={init};\n#pragma omp simd reduction(inscan,{op}:s)\nfor(int i=0;i<n;i++){{{body}}}return s;}}")
    functions.append(r"""
void scan_many(int *restrict d, int *restrict e, const int *a, int n) {
 int s=5,t=-1;
#pragma omp simd reduction(inscan,+:s) reduction(inscan,^:t)
 for(int i=0;i<n;i++) {
  s+=a[i];t^=a[i];
#pragma omp scan inclusive(s,t)
  d[i]=s;e[i]=t;
 }
}
typedef struct {int a; int b;} pair;
#pragma omp declare reduction (pairplus : pair : omp_out.a += omp_in.a, omp_out.b += omp_in.b) initializer (omp_priv = (pair){0,0})
pair scan_pair(pair *restrict d,const pair *restrict a,int n) {
 pair s={2,3};
#pragma omp simd reduction(inscan,pairplus:s)
 for(int i=0;i<n;i++) {
  s.a+=a[i].a;s.b+=a[i].b;
#pragma omp scan inclusive(s)
  d[i]=s;
 }
 return s;
}
""")
    source = "\n".join(functions)
    if simdlen:
        source = source.replace("#pragma omp simd reduction", f"#pragma omp simd simdlen({simdlen}) reduction")
    return source


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=x86-64", "-mno-sse2", "-mno-sse", "-mno-mmx"),
])
def test_scan_modes_and_combiners(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, scan_source("-mno-sse" in flags),
        (*flags, "-fopenmp-simd", "-ffast-math"))
    assert "scan_pair:" in assembly
    assert "scan_many:" in assembly
    if "-mno-sse" in flags:
        assert "Unknown def-use cycle pattern." in vect
        assert "vectorized 0 loops in function" in vect
    else:
        assert "transform scan store." in vect
        assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_scan_multiple_vector_copies(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, scan_source(simdlen=32),
        ("-march="+target, "-fopenmp-simd", "-ffast-math", "-g"))
    assert "scan_l_exclusive_add:" in assembly
    assert ".debug_info" in assembly
    assert "transform scan store." in vect
    assert "LOOP VECTORIZED" in vect
