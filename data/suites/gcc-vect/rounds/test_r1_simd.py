import re

import pytest

from test_r1_vectorizer import compile_c


CLONES = r"""
#pragma omp declare simd notinbranch
extern float scalar(float) __attribute__((const));
#pragma omp declare simd uniform(scale) linear(k:2) notinbranch
extern float uniform_linear(float x, float scale, int k) __attribute__((const));
#pragma omp declare simd uniform(base) linear(p:1) aligned(base:32) notinbranch
extern double pointer_linear(const double *base, const double *p, double x) __attribute__((pure));
#pragma omp declare simd inbranch
extern float masked(float) __attribute__((const));
#pragma omp declare simd simdlen(4) notinbranch
extern int integer_fn(int) __attribute__((const));
#pragma omp declare simd notinbranch
extern void void_fn(float *,float) __attribute__((nothrow));
void use_scalar(float *restrict d,const float *restrict a,int n) {
#pragma omp simd
  for(int i=0;i<n;i++)d[i]=scalar(a[i]);
}
void use_uniform(float *restrict d,const float *restrict a,int n,float s) {
#pragma omp simd
  for(int i=0;i<n;i++)d[i]=uniform_linear(a[i],s,2*i);
}
void use_pointer(double *restrict d,const double *restrict a,int n) {
#pragma omp simd aligned(a:32)
  for(int i=0;i<n;i++)d[i]=pointer_linear(a,a+i,a[i]);
}
void use_masked(float *restrict d,const float *restrict a,int n) {
#pragma omp simd
  for(int i=0;i<n;i++) if(a[i]>0)d[i]=masked(a[i]);
}
void use_integer(int *restrict d,const int *restrict a,int n) {
#pragma omp simd
  for(int i=0;i<n;i++)d[i]=integer_fn(a[i]);
}
void use_void(float *restrict d,const float *restrict a,int n) {
#pragma omp simd
  for(int i=0;i<n;i++)void_fn(d+i,a[i]);
}
"""


@pytest.mark.parametrize("target", ["x86-64", "haswell", "skylake-avx512"])
def test_declare_simd_calls(run_cli, tmp_path, target):
    result, assembly, vect, _ = compile_c(run_cli, tmp_path, CLONES, ("-fopenmp-simd", "-march="+target))
    assert "LOOP VECTORIZED" in vect
    assert "vectorized 1 loops in function" in vect
    assert re.search(r"call\s+_ZGV\w+_scalar", assembly)
    assert "use_uniform:" in assembly
    assert "use_pointer:" in assembly


PRAGMAS = r"""
void force(int *a,const int *b,int n) {
#pragma GCC ivdep
  for(int i=0;i<n;i++)a[i]=b[i]+1;
}
void no_vec(int *restrict a,const int *restrict b,int n) {
#pragma GCC novector
  for(int i=0;i<n;i++)a[i]=b[i]+1;
}
int omp_sum(const int *a,int n) {
  int s=0;
#pragma omp simd reduction(+:s)
  for(int i=0;i<n;i++)s+=a[i];return s;
}
void omp_reductions(const int *a,int n,int *out) {
  int s=0,p=1,min=2147483647,max=-2147483647,band=-1,bor=0,bxor=0;
#pragma omp simd reduction(+:s) reduction(*:p) reduction(min:min) reduction(max:max) reduction(&:band) reduction(|:bor) reduction(^:bxor)
  for(int i=0;i<n;i++){s+=a[i];p*=a[i];min=min<a[i]?min:a[i];max=max>a[i]?max:a[i];band&=a[i];bor|=a[i];bxor^=a[i];}
  out[0]=s;out[1]=p;out[2]=min;out[3]=max;out[4]=band;out[5]=bor;out[6]=bxor;
}
int omp_private(int *restrict d,const int *restrict a,int n) {
  int t=0,k=5,u;
#pragma omp simd private(u) linear(k:3) lastprivate(t)
  for(int i=0;i<n;i++){u=a[i]+k;t=u;d[i]=t;k+=3;}return t;
}
void omp_aligned(float *restrict d,const float *restrict a,int n) {
#pragma omp simd aligned(a,d:64) simdlen(8)
  for(int i=0;i<n;i++)d[i]=a[i]+1;
}
void omp_safelen(int *a,int n) {
#pragma omp simd safelen(4)
  for(int i=4;i<n;i++)a[i]=a[i-4]+1;
}
void omp_if(float *restrict d,const float *restrict a,int n,int flag) {
#pragma omp simd if(simd:flag)
  for(int i=0;i<n;i++)d[i]=a[i]+1;
}
void omp_never(float *restrict d,const float *restrict a,int n) {
#pragma omp simd if(0)
  for(int i=0;i<n;i++)d[i]=a[i]+1;
}
void omp_collapse(int *restrict d,const int *restrict a,int n) {
#pragma omp simd collapse(2)
  for(int i=0;i<n;i++)for(int j=0;j<7;j++)d[i*7+j]=a[i*7+j]+1;
}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fsimd-cost-model=unlimited"),
    ("-march=skylake-avx512", "-fsimd-cost-model=cheap"),
    ("-march=haswell", "-fsimd-cost-model=very-cheap", "--param=vect-induction-float=0"),
])
def test_loop_pragmas(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, PRAGMAS, ("-fopenmp-simd", *flags))
    assert "LOOP VECTORIZED" in vect
    assert "omp_sum:" in assembly
    no_vec = assembly.split("no_vec:\n", 1)[1].split(".size\tno_vec", 1)[0]
    assert not re.search(r"%[xyz]mm\d+", no_vec)


@pytest.mark.parametrize("kind", ["inclusive", "exclusive"])
@pytest.mark.parametrize("operation,initial,step", [("+", "0", "s+=a[i]"), ("*", "1", "s*=a[i]"), ("max", "-2147483647", "s=s>a[i]?s:a[i]")])
@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_simd_scan(run_cli, tmp_path, kind, operation, initial, step, target):
    body = f"{step};\n#pragma omp scan inclusive(s)\n d[i]=s;" if kind == "inclusive" else f"d[i]=s;\n#pragma omp scan exclusive(s)\n {step};"
    source = f"""int scan(int *restrict d,const int *restrict a,int n) {{
      int s={initial};
      #pragma omp simd reduction(inscan,{operation}:s)
      for(int i=0;i<n;i++) {{ {body} }}
      return s;
    }}"""
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source, ("-fopenmp-simd", "-march="+target))
    assert "scan:" in assembly
    assert "transform scan store." in vect
    assert "LOOP VECTORIZED" in vect
