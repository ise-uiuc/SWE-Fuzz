"""Bit precision, field extraction, saturation and scalar word vectors."""

import pytest

from test_r1_vectorizer import compile_c


def precision_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"), ("unsigned", "i"),
                     ("unsigned _BitInt(7)", "p7"), ("unsigned _BitInt(15)", "p15"),
                     ("unsigned _BitInt(31)", "p31")]:
        for name, expr in [("add", "a[i]+b[i]"), ("sub", "a[i]-b[i]"),
                           ("neg", "-a[i]"), ("not", "~a[i]"),
                           ("and", "a[i]&b[i]"), ("xor", "a[i]^b[i]"),
                           ("or", "a[i]|b[i]"), ("andnot", "a[i]&~b[i]"),
                           ("mul", "a[i]*b[i]"), ("shift", "a[i]>>3"),
                           ("left", "a[i]<<2"), ("min", "a[i]<b[i]?a[i]:b[i]")]:
            functions.append(f"void {tag}_{name}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
            functions.append(f"void masked_{tag}_{name}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,const {typ} *restrict m,int n){{for(int i=0;i<n;i++)if(m[i])d[i]={expr};}}")
        for op, name in [("+", "sum"), ("^", "xor"), ("&", "and"), ("|", "or")]:
            functions.append(f"{typ} red_{tag}_{name}(const {typ} *a,int n){{{typ} s=1;for(int i=0;i<n;i++)s {op}= a[i];return s;}}")
    for container, bits, tag in [("unsigned char", 8, "b"), ("unsigned short", 16, "h"),
                                 ("unsigned", 32, "i"), ("unsigned long long", 64, "l")]:
        for width in (3, 7):
            for offset in (0, 1):
                for signed in (False, True):
                    key = f"{tag}_{width}_{offset}_{int(signed)}"
                    fieldtype = container.replace("unsigned", "signed") if signed else container
                    prefix = f"{container} lo:{offset};" if offset else ""
                    suffix = f"{container} hi:{bits-width-offset};" if bits-width-offset else ""
                    declaration = f"union u_{key}{{{container} word;struct{{{prefix}{fieldtype} value:{width};{suffix}}} fields;}};"
                    functions.append(declaration)
                    for dest, dtag in [("signed char", "b"), ("int", "i"), ("long long", "l")]:
                        functions.append(f"void field_{key}_{dtag}({dest} *restrict d,const {container} *restrict a,int n){{for(int i=0;i<n;i++){{union u_{key} u;u.word=a[i];d[i]=u.fields.value;}}}}")
                    functions.append(f"void insert_{key}({container} *restrict d,const {container} *restrict a,const int *restrict b,int n){{for(int i=0;i<n;i++){{union u_{key} u;u.word=a[i];u.fields.value=b[i];d[i]=u.word;}}}}")
    functions.append(r"""
void sat_signed_byte(signed char *restrict d,const signed char *restrict a,const signed char *restrict b,int n){for(int i=0;i<n;i++){int v=a[i]+b[i];d[i]=v>127?127:v<-128?-128:v;}}
void sat_signed_short(short *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]>32767?32767:a[i]<-32768?-32768:a[i];}
void sat_unsigned_byte(unsigned char *restrict d,const short *restrict a,int n){for(int i=0;i<n;i++){long long x=a[i];d[i]=x>255?255:x<0?0:x;}}
void sat_u32(unsigned *restrict d,const unsigned *restrict a,const unsigned *restrict b,int n){for(int i=0;i<n;i++){unsigned x;int ov=__builtin_add_overflow(a[i],b[i],&x);d[i]=ov?~0u:x;}}
void sat_s32(int *restrict d,const int *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++){int x;int ov=__builtin_add_overflow(a[i],b[i],&x);d[i]=ov?(a[i]<0?(-2147483647-1):2147483647):x;}}
void sat_sub32(int *restrict d,const int *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++){int x;int ov=__builtin_sub_overflow(a[i],b[i],&x);d[i]=ov?(a[i]<0?(-2147483647-1):2147483647):x;}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
])
def test_precision_and_word_vectors(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, precision_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "bitfield_ref pattern" in vect
    assert "bit_insert pattern" in vect
    assert "sat_unsigned_byte:" in assembly
    if "-mno-sse2" in flags:
        assert "proceeding using word mode" in vect


def conditional_reductions():
    functions = []
    for typ, tag in [("signed char", "b"), ("unsigned char", "ub"),
                     ("short", "h"), ("int", "i"), ("float", "f")]:
        for bound, btag in [("n", "var"), ("127", "127"), ("257", "257")]:
            for initial in (0, 1, 42):
                functions.append(f"{typ} last_{tag}_{btag}_{initial}(const int *a,const {typ} *b,int n){{{typ} v={initial};for(int i=0;i<{bound};i++)if(a[i]>0)v=b[i];return v;}}")
    functions.append(r"""
float ordered(const float *a,int n){float s=0;for(int i=0;i<n;i++){s+=a[3*i];s+=a[3*i+1];s+=a[3*i+2];}return s;}
void ordered_groups(float *d,const float *a,int n){float s=1,t=2;for(int i=0;i<n;i++){s+=a[2*i];t+=a[2*i+1];}d[0]=s;d[1]=t;}
float ordered_double(const float *a,int n,int m){float s=1;for(int i=0;i<n;i++)for(int j=0;j<m;j++)s+=a[j*n+i];return s;}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
])
def test_conditional_and_ordered_reductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, conditional_reductions(),
                                  (*flags, "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "Detected reduction" in vect
    if "-march=icelake-server" in flags:
        assert "loop size is greater than data size" in vect
    else:
        assert "LOOP VECTORIZED" in vect
    assert "ordered_double:" in assembly
