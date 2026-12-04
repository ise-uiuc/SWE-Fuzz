"""SIMD calls with narrow lanes, pointer results and repeated linear arguments."""

import re

import pytest

from test_r1_vectorizer import compile_c


def linear_source():
    functions = []
    for width in (4, 8, 16):
        for step in (1, 3, -2):
            key = f"{width}_{str(step).replace('-', 'neg')}"
            functions.append(f"""
#pragma omp declare simd simdlen({width}) linear(k:{step}) linear(p:{step}) notinbranch
extern int linear_{key}(int x,int k,const int *p) __attribute__((pure));
void use_linear_{key}(int *restrict d,const int *restrict a,
                     unsigned char *restrict out,const unsigned char *restrict b,
                     int n,int start) {{
#pragma omp simd
  for(int i=0;i<n;i++){{
    d[i]=linear_{key}(a[i],start+{step}*i,a+{step}*i);
    out[i]=b[i]+3;
  }}
}}
""")
    for typ, tag in [("signed char", "b"), ("unsigned short", "h"),
                     ("unsigned", "u"), ("int *", "p")]:
        for width in (4, 8, 16, 32):
            for branch in ("inbranch", "notinbranch"):
                key = f"{tag}_{width}_{branch}"
                functions.append(f"""
#pragma omp declare simd simdlen({width}) {branch}
extern {typ} narrow_{key}({typ}) __attribute__((const));
void use_narrow_{key}({typ} *restrict d,{typ} const *restrict a,
                     const int *restrict m,int n) {{
#pragma omp simd
  for(int i=0;i<n;i++)d[i]=narrow_{key}(a[i]);
}}
void masked_narrow_{key}({typ} *restrict d,{typ} const *restrict a,
                        const int *restrict m,int n) {{
#pragma omp simd
  for(int i=0;i<n;i++)if(m[i])d[i]=narrow_{key}(a[i]);
}}
""")
    functions.append(r"""
#pragma omp declare simd uniform(bias) simdlen(4) notinbranch
extern int with_uniform(int x,int bias) __attribute__((const));
void bb_uniform(int *restrict d,const int *restrict a,int x) {
  d[0]=with_uniform(a[0],x);d[1]=with_uniform(a[1],x);
  d[2]=with_uniform(a[2],x);d[3]=with_uniform(a[3],x);
}
#pragma omp declare simd simdlen(4) linear(p:1) notinbranch
extern void side_effect(int *p,int x);
void void_linear(int *restrict d,const int *restrict a,
                 unsigned char *restrict b,int n) {
#pragma omp simd safelen(32)
  for(int i=0;i<n;i++){side_effect(d+i,a[i]);b[i]+=1;}
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=256",
     "--param=vect-partial-vector-usage=0"),
    ("-m32", "-march=haswell"),
])
def test_linear_and_narrow_clone_calls(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(
        run_cli, tmp_path, linear_source(), ("-fopenmp-simd", *flags))
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_linear_4_3", assembly)
    assert re.search(r"call\s+_ZGV\w+_narrow_u_4_inbranch", assembly)
    assert "masked_narrow_p_32_inbranch:" in assembly
    assert ";; Function bb_uniform " in slp
