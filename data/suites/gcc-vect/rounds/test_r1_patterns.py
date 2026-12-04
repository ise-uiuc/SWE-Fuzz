import re

import pytest

from test_r1_vectorizer import compile_c


def pattern_source():
    functions = []
    for typ, tag, bits in [("unsigned char", "u8", 8), ("unsigned short", "u16", 16), ("unsigned", "u32", 32), ("unsigned long long", "u64", 64)]:
        for name, expr in [
            ("pop", "__builtin_popcountll(a[i])"),
            ("clz", "__builtin_clzll(a[i])"),
            ("ctz", "__builtin_ctzll(a[i])"),
            ("ffs", "__builtin_ffsll(a[i])"),
            ("clzg", f"__builtin_clzg(a[i], {bits})"),
            ("ctzg", f"__builtin_ctzg(a[i], {bits})"),
            ("rotate", f"(a[i]<< (b[i]&{bits-1})) | (a[i] >> ((-b[i])&{bits-1}))"),
            ("rshift", "(a[i]>>3)+(a[i]<<2)"),
            ("avgfloor", "((unsigned long long)a[i]+b[i])>>1"),
            ("avgceil", "((unsigned long long)a[i]+b[i]+1)>>1"),
            ("absdiff", "a[i]>b[i]?a[i]-b[i]:b[i]-a[i]"),
            ("satadd", f"a[i] > ({typ})(~({typ})0)-b[i] ? ({typ})(~({typ})0) : a[i]+b[i]"),
            ("satsub", "a[i]>b[i]?a[i]-b[i]:0"),
            ("mulconst", "a[i]*19"),
        ]:
            functions.append(f"void {tag}_{name}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n){{for(int i=0;i<n;i++) d[i]={expr};}}")
    for typ, tag in [("int", "s32"), ("unsigned", "u32"), ("long long", "s64"), ("unsigned long long", "u64")]:
        for k in [2, 3, 7, 16, 31, 127, 255, -3, -8]:
            key = str(k).replace("-", "neg")
            for op, name in [("/", "div"), ("%", "mod")]:
                functions.append(f"void {tag}_{name}_{key}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=a[i]{op}({typ})({k});}}")
    functions.append(r"""
void bswap32(unsigned *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_bswap32(a[i]);}
void bswap64(unsigned long long *restrict d,const unsigned long long *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_bswap64(a[i]);}
void bitreverse(unsigned *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++){unsigned v=a[i];v=((v>>1)&0x55555555)|((v&0x55555555)<<1);v=((v>>2)&0x33333333)|((v&0x33333333)<<2);d[i]=v;}}
void highmul(unsigned *restrict d,const unsigned *restrict a,const unsigned *restrict b,int n){for(int i=0;i<n;i++)d[i]=((unsigned long long)a[i]*b[i])>>32;}
void signed_highmul(int *restrict d,const int *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++)d[i]=((long long)a[i]*b[i])>>32;}
void widening_add(int *restrict d,const short *restrict a,const short *restrict b,int n){for(int i=0;i<n;i++)d[i]=(int)a[i]+b[i];}
void widening_sub(int *restrict d,const short *restrict a,const short *restrict b,int n){for(int i=0;i<n;i++)d[i]=(int)a[i]-b[i];}
void widening_abd(int *restrict d,const short *restrict a,const short *restrict b,int n){for(int i=0;i<n;i++){int t=(int)a[i]-b[i];d[i]=__builtin_abs(t);}}
void narrowing_abs(unsigned char *restrict d,const short *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_abs(a[i]);}
void narrow_select(unsigned char *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]<0?0:a[i]>255?255:a[i];}
void pow_ops(double *restrict d,const double *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_pow(a[i],0.5)+__builtin_pow(a[i],3.0)+__builtin_pow(a[i],-0.5);}
void rounding(float *restrict d,const float *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_floorf(a[i])+__builtin_ceilf(a[i])+__builtin_roundf(a[i])+__builtin_truncf(a[i]);}
void half_to_float(float *restrict d,const _Float16 *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i];}
void float_to_half(_Float16 *restrict d,const float *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i];}
void bool_narrow(unsigned char *restrict d,const unsigned long long *restrict a,const unsigned short *restrict b,int n){for(int i=0;i<n;i++)d[i]=(a[i]!=0)^(b[i]!=0);}
struct fields { unsigned x:5; signed y:7; unsigned z:20; };
void bitfields(int *restrict d,const struct fields *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i].x+a[i].y+a[i].z;}
void store_bitfields(struct fields *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++){d[i].x=a[i];d[i].y=a[i]>>5;d[i].z=a[i]>>12;}}
void bitint(unsigned _BitInt(17) *restrict d,const unsigned _BitInt(17) *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-ffast-math", "-mprefer-vector-width=512"),
    ("-march=sapphirerapids", "-ffast-math"),
    ("-march=haswell", "-fwrapv", "-fno-tree-slp-vectorize"),
])
def test_pattern_recognition(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, pattern_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "vect_recog_divmod_pattern: detected" in vect
    assert "vect_recog_widen_mult_pattern: detected" in vect
    assert "bswap32:" in assembly
    assert "store_bitfields:" in assembly


FLOW = r"""
int find(const int *a,int n,int x){int i;for(i=0;i<n;i++)if(a[i]==x)break;return i;}
int find_zero(const char *a,int n){int i;for(i=0;i<n;i++)if(a[i]==0)break;return i;}
int two_exits(const int *a,const int *b,int n){int i;for(i=0;i<n;i++)if(a[i]<0||b[i]>20)break;return i;}
int early_store(int *restrict d,const int *restrict a,int n){int i;for(i=0;i<n;i++){if(a[i]<0)break;d[i]=a[i]*2;}return i;}
int early_after_store(int *restrict d,const int *restrict a,int n){int i;for(i=0;i<n;i++){d[i]=a[i]*2;if(a[i]<0)break;}return i;}
int early_sum(const int *a,int n){int s=0;for(int i=0;i<n;i++){if(a[i]<0)break;s+=a[i];}return s;}
int early_invariant(int *d,const int *a,const int *b,int n){int i;for(i=0;i<n;i++){if(a[i]<0)break;d[i]=a[i]+*b;}return i;}
void invariant(int *d,const int *a,const int *b,int n){for(int i=0;i<n;i++)d[i]=a[i]+*b;}
void invariant_slp(int *d,const int *a,const int *b,int n){for(int i=0;i<n;i++){d[2*i]=a[2*i]+b[0];d[2*i+1]=a[2*i+1]+b[1];}}
void nonlinear_mul(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x*=3;}}
void nonlinear_shift(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x<<=1;}}
void nonlinear_rshift(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x>>=1;}}
void nonlinear_neg(int *d,int n,int x){for(int i=0;i<n;i++){d[i]=x;x=-x;}}
void nonlinear_not(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x=~x;}}
void nonlinear_xor(unsigned *d,int n,unsigned x){for(int i=0;i<n;i++){d[i]=x;x^=0x55555555;}}
int live_last(int *restrict d,const int *restrict a,int n){int v=0;for(int i=0;i<n;i++){v=a[i]*3;d[i]=v;}return v;}
int live_two(int *restrict d,const short *restrict a,int n,int *out){int v=0,w=0;for(int i=0;i<n;i++){v=a[2*i];w=a[2*i+1];d[i]=v+w;}*out=w;return v;}
void prefix(int *d,const int *a,int n){int s=0;for(int i=0;i<n;i++){s+=a[i];d[i]=s;}}
void volatile_access(int *d,const volatile int *a,int n){for(int i=0;i<n;i++)d[i]=a[i];}
extern int external(int);
void opaque_call(int *d,const int *a,int n){for(int i=0;i<n;i++)d[i]=external(a[i]);}
void atomic_access(int *d,const int *a,int n){for(int i=0;i<n;i++)d[i]=__atomic_load_n(a+i,0);}
void unknown_stride(int *restrict d,const int *restrict a,int n,int stride){for(int i=0;i<n;i++)d[i]=a[i*stride];}
void unknown_store_stride(int *restrict d,const int *restrict a,int n,int stride){for(int i=0;i<n;i++)d[i*stride]=a[i];}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-slp-vectorize"),
    ("-march=haswell", "-fvect-cost-model=cheap"),
])
def test_control_flow_and_inductions(run_cli, tmp_path, flags):
    result, assembly, vect, _ = compile_c(run_cli, tmp_path, FLOW, flags)
    assert "LOOP VECTORIZED" in vect
    assert "not vectorized: volatile type" in vect
    assert "statement clobbers memory" in result.stderr
    assert "nonlinear_mul:" in assembly
    assert "early_store:" in assembly
