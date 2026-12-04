"""Exercise the tree vectorizer through ordinary C compilation with cc1."""

import re

import pytest


KERNELS = r"""
typedef unsigned char u8;
typedef signed char i8;
typedef unsigned short u16;
typedef short i16;
typedef unsigned int u32;
typedef unsigned long long u64;

void add(float *restrict d, const float *restrict a, const float *restrict b, int n) {
  for (int i=0;i<n;i++) d[i]=a[i]+b[i];
}
void alias_add(int *d, const int *a, const int *b, int n) {
  for (int i=0;i<n;i++) d[i]=a[i]+b[i];
}
void fixed(int *restrict d, const int *restrict a) {
  for (int i=0;i<77;i++) d[i]=a[i]*7+3;
}
void tiny(int *restrict d, const int *restrict a) {
  for (int i=0;i<3;i++) d[i]=a[i]+1;
}
void induction(int *d, int n, int start) {
  for (int i=0;i<n;i++) d[i]=start+3*i;
}
void float_induction(float *d, int n) {
  float x=0.5f; for (int i=0;i<n;i++,x+=0.25f) d[i]=x;
}
int sum(const int *a,int n) {
  int s=0; for(int i=0;i<n;i++) s+=a[i]; return s;
}
float fsum(const float *a,int n) {
  float s=0; for(int i=0;i<n;i++) s+=a[i]; return s;
}
float dot(const float *a,const float *b,int n) {
  float s=0; for(int i=0;i<n;i++) s+=a[i]*b[i]; return s;
}
int minval(const int *a,int n) {
  int s=2147483647; for(int i=0;i<n;i++) s=s<a[i]?s:a[i]; return s;
}
int lastmatch(const int *a,int n,int x) {
  int k=-1; for(int i=0;i<n;i++) if(a[i]==x) k=i; return k;
}
int firstmin(const int *a,int n) {
  int k=0,v=2147483647; for(int i=0;i<n;i++) if(a[i]<v) {v=a[i];k=i;} return k;
}
int chained_sum(const int *a,int n) {
  int s=0; for(int i=0;i<n;i++) {s+=a[2*i];s+=a[2*i+1];} return s;
}
int double_reduction(const int *a,int n,int m) {
  int s=0; for(int j=0;j<n;j++) {int t=0;for(int i=0;i<m;i++)t+=a[j*m+i];s+=t;}return s;
}
void nested(float *restrict d,const float *restrict a,int n) {
  for(int j=0;j<n;j++) for(int i=0;i<4;i++) d[4*j+i]=a[4*j+i]*2;
}
void reverse(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) d[i]=a[n-i-1]+1;
}
void strided(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[3*i]+a[3*i+1];
}
void interleave(int *restrict d,const int *restrict a,const int *restrict b,int n) {
  for(int i=0;i<n;i++){d[2*i]=a[i];d[2*i+1]=b[i];}
}
void gather(int *restrict d,const int *restrict a,const int *restrict ix,int n) {
  for(int i=0;i<n;i++) d[i]=a[ix[i]];
}
void scatter(int *restrict d,const int *restrict a,const int *restrict ix,int n) {
  for(int i=0;i<n;i++) d[ix[i]]=a[i];
}
void conditional(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) if(a[i]>0) d[i]=a[i]*3;
}
void select_mix(short *restrict d,const int *restrict a,const double *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=b[i]>0?(short)a[i]:(short)17;
}
void masked_gather(float *restrict d,const float *restrict a,const int *restrict ix,int n) {
  for(int i=0;i<n;i++)if(ix[i]>=0)d[i]=a[ix[i]];
}
void widen(int *restrict d,const short *restrict a,const short *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=(int)a[i]*(int)b[i];
}
int idot(const short *a,const short *b,int n) {
  int s=0;for(int i=0;i<n;i++)s+=(int)a[i]*(int)b[i];return s;
}
int udot(const u8 *a,const u8 *b,int n) {
  int s=0;for(int i=0;i<n;i++)s+=(int)a[i]*(int)b[i];return s;
}
int sad(const u8 *a,const u8 *b,int n) {
  int s=0;for(int i=0;i<n;i++){int t=(int)a[i]-(int)b[i];s+=t<0?-t:t;}return s;
}
int widen_sum(const u8 *a,int n) {
  int s=0;for(int i=0;i<n;i++)s+=a[i];return s;
}
void average(u8 *restrict d,const u8 *restrict a,const u8 *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=((unsigned)a[i]+b[i]+1)>>1;
}
void narrowing(u8 *restrict d,const u8 *restrict a,const u8 *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=((a[i]+b[i])*3)>>2;
}
void divmod(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]/7+a[i]%13;
}
void udivmod(u32 *restrict d,const u32 *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]/10+a[i]%16;
}
void modvar(u32 *restrict d,const u32 *restrict a,int n,u32 divisor) {
  for(int i=0;i<n;i++)d[i]=a[i]%divisor;
}
void rot(u32 *restrict d,const u32 *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=(a[i]<<7)|(a[i]>>25);
}
void shifts(u32 *restrict d,const u32 *restrict a,const u32 *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=(a[i]<<b[i])+(a[i]>>(b[i]&31));
}
void bitcounts(u32 *restrict d,const u32 *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=__builtin_popcount(a[i])+__builtin_clz(a[i])+__builtin_ctz(a[i])+__builtin_ffs(a[i]);
}
void widen_shift(u32 *restrict d,const u8 *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=(u32)a[i]<<16;
}
void bools(u8 *restrict d,const int *restrict a,const float *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=(a[i]>3)&(b[i]<2);
}
void saturating_add(u8 *restrict d,const u8 *restrict a,const u8 *restrict b,int n) {
  for(int i=0;i<n;i++){unsigned x=(unsigned)a[i]+b[i];d[i]=x>255?255:x;}
}
void saturating_sub(u32 *restrict d,const u32 *restrict a,const u32 *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]<b[i]?0:a[i]-b[i];
}
void saturating_trunc(u8 *restrict d,const u32 *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]>255?255:a[i];
}
void math_ops(float *restrict d,const float *restrict a,const float *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=__builtin_sqrtf(a[i])+__builtin_fabsf(b[i])+__builtin_powf(a[i],2.0f);
}
void conversions(double *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) d[i]=(double)a[i];
}
void truncations(short *restrict d,const double *restrict a,int n) {
  for(int i=0;i<n;i++) d[i]=(short)a[i];
}
void complex_mul(_Complex float *restrict d,const _Complex float *restrict a,const _Complex float *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]*b[i];
}
void aligned(float *restrict d,const float *restrict a,int n) {
  d=__builtin_assume_aligned(d,64);a=__builtin_assume_aligned(a,64);
  for(int i=0;i<n;i++) d[i]=a[i]+1;
}
void misaligned(float *restrict d,const float *restrict a,int n) {
  d=__builtin_assume_aligned(d,32,4);a=__builtin_assume_aligned(a,32,8);
  for(int i=0;i<n;i++) d[i]=a[i]+1;
}
void backward(float *restrict d,const float *restrict a,int n) {
  for(int i=n-1;i>=0;--i)d[i]=a[i]+1;
}
void recurrence(int *a,int n) {
  for(int i=1;i<n;i++)a[i]=a[i-1]+3;
}
void distance(int *a,int n) {
  for(int i=8;i<n;i++)a[i]=a[i-8]+3;
}
struct triple {float x,y,z;};
void triples(struct triple *restrict d,const struct triple *restrict a,int n) {
  for(int i=0;i<n;i++){d[i].x=a[i].x*2;d[i].y=a[i].y*3;d[i].z=a[i].z*4;}
}
void slp4(float *restrict d,const float *restrict a,const float *restrict b) {
  d[0]=a[0]+b[0];d[1]=a[1]+b[1];d[2]=a[2]+b[2];d[3]=a[3]+b[3];
}
void slp_permute(int *restrict d,const int *restrict a) {
  d[0]=a[3]+1;d[1]=a[1]+2;d[2]=a[2]+3;d[3]=a[0]+4;
}
"""


def compile_c(run_cli, tmp_path, source, flags=()):
    c = tmp_path / "input.c"
    c.write_text(source)
    asm = tmp_path / "output.s"
    vect = tmp_path / "vect.txt"
    slp = tmp_path / "slp.txt"
    result = run_cli(
        "-quiet", "-std=gnu11", "-O3", "-ftree-vectorize",
        "-fno-vect-cost-model", "-fdump-tree-vect-details=" + str(vect),
        "-fdump-tree-slp-details=" + str(slp), "-fopt-info-vec-all",
        *flags, str(c), "-o", str(asm), cwd=tmp_path, timeout=90,
        env={"LC_ALL": "C"},
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert asm.is_file()
    return result, asm.read_text(), vect.read_text() if vect.exists() else "", slp.read_text() if slp.exists() else ""


@pytest.mark.parametrize("flags", [
    (),
    ("-O2", "-fvect-cost-model=very-cheap"),
    ("-fvect-cost-model=cheap", "-march=nehalem"),
    ("-fvect-cost-model=dynamic", "-march=haswell"),
    ("-march=haswell", "-ffast-math"),
    ("-march=skylake-avx512", "-ffast-math"),
    ("-march=icelake-server", "-ffast-math", "-mprefer-vector-width=512"),
    ("-march=znver4", "-ffast-math", "-mprefer-vector-width=256"),
    ("-march=haswell", "-mprefer-vector-width=128", "--param=vect-max-version-for-alias-checks=0"),
    ("-march=skylake-avx512", "--param=vect-epilogues-nomask=0"),
    ("-march=haswell", "--param=vect-max-peeling-for-alignment=0", "--param=vect-partial-vector-usage=0"),
    ("-march=haswell", "-fno-tree-slp-vectorize", "-ffast-math"),
    ("-march=haswell", "-fno-tree-loop-vectorize", "-ffast-math"),
], ids=["sse2", "o2", "sse4", "avx2-cost", "avx2-fast", "avx512", "avx512-full", "zen4", "width128-noalias", "masked-epilogue", "nopeel", "loop-only", "slp-only"])
def test_kernel_matrix(run_cli, tmp_path, flags):
    result, assembly, vect, slp = compile_c(run_cli, tmp_path, KERNELS, flags)
    assert "optimized:" in result.stderr
    assert "vectorized" in result.stderr
    for name in re.findall(r"^(?:void|int|float) (\w+)\(", KERNELS, re.M):
        assert re.search(r"^" + name + r":$", assembly, re.M), name
    if "-fno-tree-loop-vectorize" not in flags:
        assert "LOOP VECTORIZED" in vect
        assert "vectorized 1 loops in function" in vect
    if "-fno-tree-slp-vectorize" not in flags:
        assert "Basic block will be vectorized" in slp
