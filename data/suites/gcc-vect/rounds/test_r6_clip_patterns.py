"""Clip before narrowing and subtract a wide value from a promoted lane."""

import pytest

from test_r1_vectorizer import compile_c


def clipping_source():
    functions = []
    for small, wide, tag, limit in [
        ("unsigned char", "unsigned", "b", 255),
        ("unsigned short", "unsigned", "h", 65535),
        ("unsigned char", "unsigned long long", "bl", 255),
        ("unsigned", "unsigned long long", "i", 4294967295),
    ]:
        for variant in ("select", "ge_select", "mul", "mask", "min"):
            x, y = f"({wide})a[i]", "b[i]"
            if variant == "select":
                expr = f"{x}<{y}?0:{x}-{y}"
            elif variant == "ge_select":
                expr = f"{x}>={y}?({small})({x}-{y}):({small})0"
            elif variant == "mul":
                expr = f"({x}-{y})*({wide})({x}>={y})"
            elif variant == "mask":
                expr = f"({x}-{y})&-({wide})({x}>={y})"
            else:
                expr = f"{x}-({x}<{y}?{x}:{y})"
            functions.append(f"void sub_{tag}_{variant}({small} *restrict d,const {small} *restrict a,const {wide} *restrict b,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
        signed = "long long" if "long long" in wide else "int"
        signed_small = {"unsigned char": "signed char", "unsigned short": "short", "unsigned": "int"}[small]
        for src, stag in [(signed, "wide"), (signed_small, "small")]:
            # The intermediate widening tests whether promotion can be undone.
            intermediate = "long long" if stag == "small" else signed
            for variant in ("clip", "clip_shared", "select", "select_const"):
                if variant.startswith("clip"):
                    expr = f"x<0?0:x>{limit}?{limit}:x"
                elif variant == "select":
                    expr = f"a[i]>b[i]?({signed})a[i]:({signed})b[i]"
                else:
                    expr = f"a[i]>0?({signed})a[i]:7"
                extra = "out[i]=x;" if variant == "clip_shared" else ""
                functions.append(f"void clip_{tag}_{stag}_{variant}({small} *restrict d,const {src} *restrict a,const {src} *restrict b,{intermediate} *restrict out,int n){{for(int i=0;i<n;i++){{{intermediate} x=a[i];d[i]={expr};{extra}}}}}")
    functions.append(r"""
void clip_signed_byte(unsigned char *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++){int x=a[i];d[i]=x<0?0:x>255?255:x;}
}
void clip_promoted_short(unsigned char *restrict d,const short *restrict a,int n) {
  for(int i=0;i<n;i++){int x=a[i];d[i]=x<0?0:x>255?255:x;}
}
void float_select(double *restrict d,const float *restrict a,const float *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]>0?(double)a[i]:(double)b[i];
}
void float_select_const(double *restrict d,const float *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]>0?(double)a[i]:3.0;
}
void select_to_int(int *restrict d,const float *restrict a,const float *restrict b,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]>b[i]?(int)a[i]:(int)b[i];
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-forwprop", "-fno-tree-dominator-opts"),
])
def test_saturating_narrow_patterns(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, clipping_source(), (*flags, "-ffast-math"))
    assert "sub_h_mul:" in assembly
    assert "clip_promoted_short:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "vect_recog_cond_expr_convert_pattern: detected" in vect
