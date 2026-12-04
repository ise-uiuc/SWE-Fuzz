"""Call SIMD clones with different ABI widths, masks and SLP group sizes."""

import re

import pytest

from test_r1_vectorizer import compile_c


def clone_source():
    functions = []
    for result, arg, tag in [("double", "float", "df"), ("float", "double", "fd"), ("long long", "int", "li"), ("int", "long long", "il")]:
        for width in (2, 4, 8, 16, 32):
            for branch in ("notinbranch", "inbranch"):
                name = f"clone_{tag}_{width}_{branch}"
                functions.append(f"\n#pragma omp declare simd simdlen({width}) {branch}\nextern {result} {name}({arg}, {arg}) __attribute__((const));")
                for kind in ("loop", "masked", "bb", "splat"):
                    fname = f"use_{tag}_{width}_{branch}_{kind}"
                    if kind == "bb":
                        body = ''.join(f"d[{j}]={name}(a[{j}],b[{j}]);" for j in range(width))
                    else:
                        call = f"{name}(a[i],b[i])" if kind != "splat" else f"{name}(x,x)"
                        body = "\n#pragma omp simd\nfor(int i=0;i<n;i++) "
                        if kind == "masked":
                            body += "if(a[i]>0) "
                        body += f"d[i]={call};"
                    functions.append(f"void {fname}({result} *restrict d,const {arg} *restrict a,const {arg} *restrict b,int n,{arg} x){{{body}}}")
    functions.append(r"""
#pragma omp declare simd uniform(step) linear(k:step) notinbranch
extern int variable_step(int x,int k,int step) __attribute__((const));
#pragma omp declare simd uniform(x) notinbranch
extern int uniform_only(int x) __attribute__((const));
#pragma omp declare simd uniform(p) aligned(p:64) notinbranch
extern int pointer_uniform(const int *p,int x) __attribute__((pure));
void bad_uniform(int *restrict d,const int *restrict a,int n){
#pragma omp simd
for(int i=0;i<n;i++)d[i]=uniform_only(a[i]);}
void variable_linear(int *restrict d,const int *restrict a,int n,int k,int step){
#pragma omp simd linear(k:step)
for(int i=0;i<n;i++){d[i]=variable_step(a[i],k,step);k+=step;}}
void aligned_uniform(int *restrict d,const int *restrict a,int n){a=__builtin_assume_aligned(a,64);
#pragma omp simd
for(int i=0;i<n;i++)d[i]=pointer_uniform(a,a[i]);}
void unaligned_uniform(int *restrict d,const int *restrict a,int n){
#pragma omp simd
for(int i=0;i<n;i++)d[i]=pointer_uniform(a,a[i]);}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=0"),
])
def test_clone_abi_widths_and_masks(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, clone_source(),
                                      ("-fopenmp-simd", *flags))
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp
    assert re.search(r"call\s+_ZGV\w+_clone_df_8_notinbranch", assembly)
    assert re.search(r"call\s+_ZGV\w+_clone_fd_8_inbranch", assembly)
    bad = vect.split(";; Function bad_uniform ", 1)[1].split(";; Function ", 1)[0]
    assert "vectorized 0 loops in function" in bad
