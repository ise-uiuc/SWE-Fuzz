import re

import pytest

from test_r1_vectorizer import compile_c


ADVANCED = r"""
void base(int *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}
int diff(int *restrict d,const int *restrict a,int n){int t=5;for(int i=0;i<n;i++){d[i]=a[i]-t;t=a[i];}return t;}
void diff2(int *restrict d,const int *restrict a,int n){int x=5,y=7;for(int i=0;i<n;i++){d[2*i]=a[2*i]-x;d[2*i+1]=a[2*i+1]-y;x=a[2*i];y=a[2*i+1];}}
void diff3(int *restrict d,const int *restrict a,int n){int x=5,y=7,z=9;for(int i=0;i<n;i++){d[3*i]=a[3*i]-x;d[3*i+1]=a[3*i+1]-y;d[3*i+2]=a[3*i+2]-z;x=a[3*i];y=a[3*i+1];z=a[3*i+2];}}
void shift_mul(unsigned *d,int n){unsigned x=1;for(int i=0;i<n;i++){d[i]=x;x*=3;}}
void shift_neg(int *d,int n){int x=5;for(int i=0;i<n;i++){d[i]=x;x=-x;}}
void float_mul(float *d,int n){float x=1;for(int i=0;i<n;i++){d[i]=x;x*=3;}}
void longshift(unsigned long *d,int n,unsigned long x){for(int i=0;i<n;i++){d[i]=x;x>>=13;}}
void peel_shift(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x*=3;}}
void four_ivs(int *d,int n,int a,int b,int c,int e){for(int i=0;i<n;i++){d[4*i]=a;d[4*i+1]=b;d[4*i+2]=c;d[4*i+3]=e;a+=2;b+=2;c+=2;e+=2;}}
void same_ivs(int *d,int n,int a){for(int i=0;i<n;i++){d[4*i]=a;d[4*i+1]=a+1;d[4*i+2]=a+2;d[4*i+3]=a+3;a+=4;}}
void pointer_iv(int **d,int *a,int n){for(int i=0;i<n;i++)d[i]=a+i;}
int nested_iv(int *restrict d,int n,int m,int start){int s=0;for(int j=0;j<n;j++){int x=start;for(int i=0;i<m;i++,x+=3)s+=d[i*n+j]+x;d[j]=s;}return s;}
void step_bound(int *a,int n,int step){for(int i=0;i<n;i++)a[i*step]=a[i*step+1]+1;}
void step_bound2(int *a,int n,int step){for(int i=0;i<n;i++){a[i*step]=a[i*step+2]+1;a[i*step+1]=a[i*step+3]+2;}}
int uncounted(const int *a,int x){int i=0;while(a[i]!=x)i++;return i;}
int uncounted_rev(const int *a,int x){int i=0;while(a[-i]!=x)i++;return i;}
int uncounted_byte(const char *a){int i=0;while(a[i])i++;return i;}
int uncounted_two(const int *a,const int *b){int i=0;while(a[i]&&b[i])i++;return i;}
int uncounted_sum(const int *a){int s=0,i=0;while(a[i]){s+=a[i];i++;}return s;}
int bounds(const int *a,int *restrict d,unsigned long n){unsigned long i;for(i=0;i<n;i++){if(a[i]<0)break;d[i]=a[i]+1;}return i;}
void ptr_loop(float *restrict d,const float *restrict a,const float *end){while(a!=end){*d++=*a++*2;}}
void ptr_step(int *d,const int *a,const int *end){while(a!=end){*d++=*a;a+=3;}}
void nested_fixed(int *restrict d,const int *restrict a,int n){for(int j=0;j<n;j++){int x=0;for(int i=0;i<128;i++){x+=a[i*n+j];}d[j]=x;}}
void mixed_induction(double *d,const unsigned short *a,int n){double x=1;for(int i=0;i<n;i++,x+=0.5)d[i]=a[i]+x;}
void copy_bits(unsigned *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++){union {unsigned v;struct{unsigned x:7;unsigned y:25;} b;}u;u.v=a[i];u.b.x=3;d[i]=u.v;}}
void extract_bits(int *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++){union {unsigned v;struct{signed x:7;unsigned y:25;} b;}u;u.v=a[i];d[i]=u.b.x;}}
void cond_bits(int *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++){union {unsigned v;struct{unsigned x:7;unsigned y:25;} b;}u;u.v=a[i];if(u.b.x==0)d[i]=17;}}
void complex_add(_Complex double *restrict d,const _Complex double *restrict a,const _Complex double *restrict b,int n){for(int i=0;i<n;i++)d[i]=a[i]+b[i];}
void complex_product(_Complex double *restrict d,const _Complex double *restrict a,const _Complex double *restrict b,int n){for(int i=0;i<n;i++)d[i]=a[i]*b[i];}
void complex_conj(_Complex float *restrict d,const _Complex float *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_conjf(a[i]);}
void mixed_ops(float *restrict d,const float *restrict a,const float *restrict b,int n){for(int i=0;i<n;i++){d[4*i]=a[4*i]+b[4*i];d[4*i+1]=a[4*i+1]-b[4*i+1];d[4*i+2]=a[4*i+2]+b[4*i+2];d[4*i+3]=a[4*i+3]-b[4*i+3];}}
#pragma omp declare simd linear(p:1) notinbranch
extern int readlocal(const int *p) __attribute__((pure));
#pragma omp declare simd uniform(p) notinbranch
extern int readuniform(const int *p,int x) __attribute__((pure));
#pragma omp declare simd simdlen(16) notinbranch
extern double mixedcall(int x,float y,double z) __attribute__((const));
#pragma omp declare simd
extern int noargs(void) __attribute__((const));
void private_call(int *restrict d,const int *restrict a,int n){int t;
#pragma omp simd private(t)
for(int i=0;i<n;i++){t=a[i];d[i]=readlocal(&t);}}
void private_array(int *restrict d,const int *restrict a,int n){int t[2];
#pragma omp simd private(t)
for(int i=0;i<n;i++){t[0]=a[i];t[1]=a[i]+1;d[i]=readlocal(t+1);}}
void uniform_call(int *restrict d,const int *restrict a,int n){
#pragma omp simd aligned(a:64)
for(int i=0;i<n;i++)d[i]=readuniform(a,a[i]);}
void mixed_call(double *restrict d,const int *restrict a,const float *restrict b,int n){
#pragma omp simd
for(int i=0;i<n;i++)d[i]=mixedcall(a[i],b[i],d[i]);}
void empty_call(int *restrict d,int n){
#pragma omp simd
for(int i=0;i<n;i++)d[i]=noargs();}
void lane_temp(int *restrict d,const int *restrict a,int n){int t[4];
#pragma omp simd private(t)
for(int i=0;i<n;i++){for(int j=0;j<4;j++)t[j]=a[i]+j;d[i]=t[a[i]&3];}}
"""


@pytest.mark.parametrize("flags", [
    ("-march=core2", "-mtune=generic", "-g"),
    ("-march=haswell", "-g", "-ffast-math"),
    ("-march=skylake-avx512", "-g", "--param=vect-partial-vector-usage=2", "-ffast-math"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2", "-ffast-math"),
    ("-march=haswell", "-fno-tree-slp-vectorize", "-g"),
    ("-march=haswell", "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-im", "-ffast-math"),
])
def test_recurrences_uncounted_and_private_lanes(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, ADVANCED, ("-fopenmp-simd", *flags))
    assert "LOOP VECTORIZED" in vect
    assert "private_call:" in assembly
    assert "uncounted:" in assembly
    assert "Loop being analyzed as uncounted" in vect
    if "-g" in flags:
        assert ".debug_info" in assembly
