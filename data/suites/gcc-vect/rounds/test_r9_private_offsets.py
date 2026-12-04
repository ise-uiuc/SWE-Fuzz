"""Diagnose offset and non-linear private-array pointers in SIMD calls."""

import re

import pytest

from test_r1_vectorizer import compile_c


def private_offset_source():
    functions = []
    for typ, tag in [("int", "i"), ("unsigned char", "b"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            key = f"{tag}_{width}"
            functions.append(f"#pragma omp declare simd linear(p:{width}) notinbranch\n"
                             f"extern {typ} offset_{key}({typ} *p,{typ} x);")
            for offset, name in [("1", "constant"), ("k", "variable"),
                                  ("i&1", "alternating")]:
                functions.append(f"""
void use_offset_{key}_{name}({typ} *restrict d,const {typ} *restrict a,int n,int k) {{
  {typ} t[{width}];
#pragma omp simd private(t) safelen(64)
  for(int i=0;i<n;i++) {{
    t[0]=a[i];t[1]=a[i]+1;
    d[i]=offset_{key}(t+({offset}),a[i]);
  }}
}}
""")
    functions.append("""
#pragma omp declare simd notinbranch
extern int zero_arguments(void) __attribute__((pure));
void use_zero_arguments(int *restrict d,const int *restrict a,int n) {
#pragma omp simd
  for(int i=0;i<n;i++)d[i]=a[i]+zero_arguments();
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fno-tree-forwprop"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_private_array_offset_rejections(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_offset_source(),
        (*flags, "-fopenmp-simd", "-fno-tree-loop-im", "-fno-tree-pre",
         "-fno-tree-loop-distribute-patterns"))
    assert "use_offset_i_3_alternating:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    section = vect.split(";; Function use_offset_i_2_constant ", 1)[1].split(";; Function ", 1)[0]
    assert "not vectorized: relevant stmt not supported:" in section
    assert "vectorized 0 loops in function" in section
    assert re.search(r"call\s+offset_i_2\b", assembly)
    section = vect.split(";; Function use_zero_arguments ", 1)[1].split(";; Function ", 1)[0]
    assert "vectorized 0 loops in function" in section

