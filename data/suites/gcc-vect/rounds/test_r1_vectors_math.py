import pytest

from test_r1_vectorizer import compile_c


VECTORS = r"""
typedef int v4i __attribute__((vector_size(16)));
typedef int v8i __attribute__((vector_size(32)));
typedef float v4f __attribute__((vector_size(16)));
typedef double v2d __attribute__((vector_size(16)));
v4i construct(const int *a,const int *b){return (v4i){a[0]+b[0],a[1]+b[1],a[2]+b[2],a[3]+b[3]};}
v4i insert(const int *a,const int *b){v4i x={0,0,0,0};x[0]=a[0]+b[0];x[1]=a[1]+b[1];x[2]=a[2]+b[2];x[3]=a[3]+b[3];return x;}
v4i insert_existing(v4i x,const int *a){x[0]=a[0]+1;x[1]=a[1]+2;x[2]=a[2]+3;return x;}
v8i construct8(const int *a){return (v8i){a[0]+1,a[1]+2,a[2]+3,a[3]+4,a[4]+5,a[5]+6,a[6]+7,a[7]+8};}
v4f mixed(const float *a,const float *b){return (v4f){a[0]+b[0],a[1]-b[1],a[2]+b[2],a[3]-b[3]};}
v4i compare(const int *a,const int *b){return (v4i){a[0]<b[0],a[1]<b[1],a[2]<b[2],a[3]<b[3]};}
v4i splat(int x){return (v4i){x,x,x,x};}
v4i invariants(int a,int b,int c,int d){return (v4i){a+1,b+2,c+3,d+4};}
v2d conversions(const int *a){return (v2d){(double)a[0],(double)a[1]};}
v4f cast4(const int *a){return (v4f){(float)a[0],(float)a[1],(float)a[2],(float)a[3]};}
v4i phi(int x,const int *a,const int *b){v4i v;if(x)v=(v4i){a[0]+1,a[1]+2,a[2]+3,a[3]+4};else v=(v4i){b[0]+1,b[1]+2,b[2]+3,b[3]+4};return v;}
void vector_loop(v4f *restrict d,const v4f *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]+(v4f){1,2,3,4};}
void shuffled(v4i *d,const int *a){v4i x={a[0]+1,a[1]+2,a[2]+3,a[3]+4};*d=__builtin_shufflevector(x,x,3,1,2,0);}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-Wno-psabi"),
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fvect-cost-model=cheap", "-fno-tree-loop-vectorize"),
])
def test_vector_constructor_slp_roots(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, VECTORS, flags)
    assert "construct:" in assembly
    assert "insert_existing:" in assembly
    assert "Basic block will be vectorized" in slp
    assert "Analyzing vectorizable constructor:" in slp


def math_source():
    funcs = []
    for typ, tag, suffix in [("float", "f", "f"), ("double", "d", "")]:
        for name, expr in [
            ("sqrt", f"__builtin_sqrt{suffix}(a[i])"),
            ("abs", f"__builtin_fabs{suffix}(a[i])"),
            ("fma", f"__builtin_fma{suffix}(a[i],b[i],c[i])"),
            ("copysign", f"__builtin_copysign{suffix}(a[i],b[i])"),
            ("floor", f"__builtin_floor{suffix}(a[i])"),
            ("ceil", f"__builtin_ceil{suffix}(a[i])"),
            ("round", f"__builtin_round{suffix}(a[i])"),
            ("rint", f"__builtin_rint{suffix}(a[i])"),
            ("trunc", f"__builtin_trunc{suffix}(a[i])"),
            ("nearby", f"__builtin_nearbyint{suffix}(a[i])"),
            ("fmin", f"__builtin_fmin{suffix}(a[i],b[i])"),
            ("fmax", f"__builtin_fmax{suffix}(a[i],b[i])"),
            ("sin", f"__builtin_sin{suffix}(a[i])"),
            ("cos", f"__builtin_cos{suffix}(a[i])"),
            ("exp", f"__builtin_exp{suffix}(a[i])"),
            ("log", f"__builtin_log{suffix}(a[i])"),
            ("hypot", f"__builtin_hypot{suffix}(a[i],b[i])"),
        ]:
            funcs.append(f"void {tag}_{name}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,const {typ} *restrict c,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
    for source, tag1 in [("signed char", "i8"), ("unsigned char", "u8"), ("short", "i16"), ("unsigned short", "u16"), ("int", "i32"), ("unsigned", "u32"), ("long long", "i64"), ("unsigned long long", "u64"), ("float", "f32"), ("double", "f64"), ("_Float16", "f16"), ("_Bool", "b")]:
        for dest, tag2 in [("signed char", "i8"), ("long long", "i64"), ("float", "f32"), ("double", "f64"), ("_Float16", "f16"), ("_Bool", "b")]:
            funcs.append(f"void cvt_{tag1}_{tag2}({dest} *restrict d,const {source} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({dest})a[i];}}")
    funcs.append(r"""
void half_add(_Float16 *restrict d,const _Float16 *restrict a,const _Float16 *restrict b,int n){for(int i=0;i<n;i++)d[i]=a[i]+b[i];}
void half_mul(_Float16 *restrict d,const _Float16 *restrict a,const _Float16 *restrict b,int n){for(int i=0;i<n;i++)d[i]=a[i]*b[i];}
void bswap16(unsigned short *restrict d,const unsigned short *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_bswap16(a[i]);}
void shift_scalar(unsigned short *restrict d,const unsigned short *restrict a,int n,int k){for(int i=0;i<n;i++)d[i]=a[i]<<k;}
void rotate_scalar(unsigned *restrict d,const unsigned *restrict a,int n,unsigned k){for(int i=0;i<n;i++)d[i]=(a[i]<<(k&31))|(a[i]>>((-k)&31));}
void copysign_bits(float *restrict d,const float *restrict a,const float *restrict b,int n){for(int i=0;i<n;i++)d[i]=__builtin_copysignf(__builtin_fabsf(a[i])+1,b[i]);}
""")
    return "\n".join(funcs)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-ffast-math"),
    ("-march=haswell", "-fno-math-errno"),
    ("-march=haswell", "-ffast-math", "-mveclibabi=svml"),
    ("-march=sapphirerapids", "-ffast-math", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-ffast-math", "-mno-gather", "-mno-scatter"),
])
def test_builtins_and_conversion_chains(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, math_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "f_sqrt:" in assembly
    assert "cvt_u64_f32:" in assembly
    assert "half_add:" in assembly
