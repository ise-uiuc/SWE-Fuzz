"""High-part multiplication, mixed-sign dot products and shift rewrites."""

import pytest

from test_r1_vectorizer import compile_c


def quantized_source():
    functions = []
    for typ, wide, tag, bits in [("short", "int", "h", 16),
                                 ("unsigned short", "unsigned", "uh", 16),
                                 ("int", "long long", "i", 32),
                                 ("unsigned", "unsigned long long", "u", 32),
                                 ("long long", "__int128", "l", 64),
                                 ("unsigned long long", "unsigned __int128", "ul", 64)]:
        for rhs, rtag in [(typ, "same"), (typ.replace("unsigned", "signed") if "unsigned" in typ else "unsigned " + typ, "mixed")]:
            for shift in (bits-2, bits-1, bits):
                for rounding in (False, True):
                    expr = f"(({wide})a[i]*({wide})b[i])>>{shift}"
                    if rounding:
                        expr = f"(({expr})+1)>>1"
                    functions.append(f"void high_{tag}_{rtag}_{shift}_{int(rounding)}({typ} *restrict d,const {typ} *restrict a,const {rhs} *restrict b,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
    for typ, tag in [("unsigned char", "b"), ("int", "i"),
                     ("unsigned long long", "ul"), ("long long", "l")]:
        for coefficient in (3, 5, 7, 11, 13, 23, 31, 45, 63, 85, 127, 255,
                            257, 511, 65537, -3, -7, -23, -85):
            key = str(coefficient).replace("-", "neg")
            functions.append(f"void multiply_{tag}_{key}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=a[i]*({typ})({coefficient});}}")
    for at, bt, tag in [("signed char", "unsigned char", "su"),
                        ("unsigned char", "signed char", "us"),
                        ("short", "unsigned short", "hs"),
                        ("int", "unsigned", "is")]:
        for acc, atag in [("int", "i"), ("long long", "l")]:
            functions.append(f"{acc} dot_{tag}_{atag}(const {at} *a,const {bt} *b,int n){{{acc} s=17;for(int i=0;i<n;i++)s+=({acc})a[i]*({acc})b[i];return s;}}")
    for typ, tag, bits in [("unsigned short", "h", 16), ("unsigned", "i", 32),
                           ("unsigned long long", "l", 64)]:
        for count, ctag in [("unsigned char", "b"), ("unsigned long long", "l")]:
            for opname, expr in [("left", f"a[i]<<(b[i]&{bits-1})"),
                                  ("right", f"a[i]>>(b[i]&{bits-1})"),
                                  ("rot", f"(a[i]<<(b[i]&{bits-1}))|(a[i]>>((-b[i])&{bits-1}))")]:
                functions.append(f"void shift_{tag}_{ctag}_{opname}({typ} *restrict d,const {typ} *restrict a,const {count} *restrict b,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
    functions.append(r"""
#pragma omp declare simd notinbranch
extern double exp(double) __attribute__((const));
#pragma omp declare simd notinbranch
extern float expf(float) __attribute__((const));
void power2(double *restrict d,const double *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_pow(2.0,a[i]);}
void power4f(float *restrict d,const float *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_powf(4.0f,a[i]);}
void power_negative(double *restrict d,const double *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_pow(-2.0,a[i]);}
void promoted_swap(unsigned short *restrict d,const unsigned *restrict a,int n){for(int i=0;i<n;i++)d[i]=__builtin_bswap16(a[i]);}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=x86-64", "-fwrapv", "-fno-tree-slp-vectorize"),
])
def test_quantized_multiply_and_shift_patterns(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, quantized_source(),
        (*flags, "-fopenmp-simd", "-ffast-math"))
    assert "high_h_same_14_1:" in assembly
    assert "vect_recog_mulhs_pattern: detected" in vect
    assert "vect_recog_dot_prod_pattern: detected" in vect
    assert "LOOP VECTORIZED" in vect
