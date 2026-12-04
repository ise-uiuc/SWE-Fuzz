"""Addressable OpenMP private objects passed to linear SIMD arguments."""

import re

import pytest

from test_r1_vectorizer import compile_c


def private_source():
    functions = []
    for typ, tag in [("int", "i"), ("double", "d"), ("unsigned char", "b")]:
        for width in (4, 8, 16):
            for result in (False, True):
                key = f"{tag}_{width}_{int(result)}"
                ret = typ if result else "void"
                functions.append(
                    f"#pragma omp declare simd simdlen({width}) linear(p:1) notinbranch\n"
                    f"extern {ret} update_{key}({typ} *p,{typ} x);")
                call = f"update_{key}(&t,a[i])"
                body = f"t={call};" if result else f"{call};"
                functions.append(f"""
void private_{key}({typ} *restrict d,const {typ} *restrict a,int n) {{
  {typ} t;
#pragma omp simd private(t) safelen(64)
  for(int i=0;i<n;i++){{t=a[i];{body}d[i]=t;}}
}}
""")
        for width in (2, 3, 4):
            functions.append(f"""
#pragma omp declare simd linear(p:{width}) notinbranch
extern {typ} array_{tag}_{width}({typ} *p,{typ} x);
void private_array_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,int n) {{
  {typ} t[{width}];
#pragma omp simd private(t) safelen(64)
  for(int i=0;i<n;i++) {{
    t[0]=a[i];t[{width-1}]=a[i]+1;
    d[i]=array_{tag}_{width}(t,a[i])+t[{width-1}];
  }}
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_private_addresses_in_simd_clone_calls(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_source(),
        (*flags, "-fopenmp-simd", "-fno-tree-loop-distribute-patterns"))
    assert "private_array_i_3:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_update_i_4_0\b", assembly)

