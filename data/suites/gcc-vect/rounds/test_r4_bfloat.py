"""bfloat16 and half arithmetic with native and emulated vector operations."""

import pytest

from test_r1_vectorizer import compile_c


def small_float_source():
    functions = []
    types = [("__bf16", "bf"), ("_Float16", "hf"), ("float", "f"), ("double", "d")]
    for typ, tag in types:
        for name, expr in [("add", "a[i]+b[i]"), ("mul", "a[i]*b[i]"),
                           ("div", "a[i]/b[i]"), ("neg", "-a[i]"),
                           ("min", "a[i]<b[i]?a[i]:b[i]"),
                           ("max", "a[i]>b[i]?a[i]:b[i]"),
                           ("fma", "a[i]*b[i]+c[i]"),
                           ("abs", "a[i]<0?-a[i]:a[i]")]:
            for masked in (False, True):
                check = "if(m[i]>0)" if masked else ""
                functions.append(f"void fp_{tag}_{name}_{int(masked)}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,const {typ} *restrict c,const int *restrict m,int n){{for(int i=0;i<n;i++){check}d[i]={expr};}}")
        for dtype, dtag in [*types, ("int", "i"), ("unsigned char", "b"), ("unsigned long long", "u64")]:
            functions.append(f"void cvt_{tag}_{dtag}({dtype} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({dtype})a[i];}}")
            functions.append(f"void back_{tag}_{dtag}({typ} *restrict d,const {dtype} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({typ})a[i];}}")
        functions.append(f"{typ} red_{tag}(const {typ} *a,int n){{{typ} s=0;for(int i=0;i<n;i++)s+=a[i];return s;}}")
        functions.append(f"float dot_{tag}(const {typ} *a,const {typ} *b,int n){{float s=1;for(int i=0;i<n;i++)s+=(float)a[i]*(float)b[i];return s;}}")
        functions.append(f"void slp_{tag}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b){{d[0]=a[0]+b[0];d[1]=a[1]-b[1];d[2]=a[2]+b[2];d[3]=a[3]-b[3];}}")
    for typ, tag, suffix in [("float", "f", "f"), ("double", "d", "")]:
        for op in ("fmin", "fmax"):
            functions.append(f"{typ} reduce_{tag}_{op}(const {typ} *a,int n,{typ} s){{for(int i=0;i<n;i++)s=__builtin_{op}{suffix}(s,a[i]);return s;}}")
            functions.append(f"{typ} reduce_chain_{tag}_{op}(const {typ} *a,int n,{typ} s){{for(int i=0;i<n;i++){{s=__builtin_{op}{suffix}(s,a[2*i]);s=__builtin_{op}{suffix}(s,a[2*i+1]);}}return s;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell", "-ffast-math"),
    ("-march=sapphirerapids", "-ffast-math", "-mprefer-vector-width=512"),
    ("-march=diamondrapids", "-ffast-math", "-mprefer-vector-width=512"),
    ("-march=diamondrapids", "-fno-math-errno", "-fno-trapping-math", "-fno-signed-zeros"),
])
def test_small_float_vector_operations(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, small_float_source(), flags)
    assert "fp_bf_add_0:" in assembly
    assert "cvt_bf_hf:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp
    assert "vector(32) __bf16" in vect or "vector(16) __bf16" in vect or "vector(8) __bf16" in vect
