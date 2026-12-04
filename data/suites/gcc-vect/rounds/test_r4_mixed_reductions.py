"""Reduction chains combining dot products, SADs and widening sums."""

import pytest

from test_r1_vectorizer import compile_c


def mixed_source():
    functions = []
    for accum, tag in [("int", "i"), ("unsigned", "u"), ("long long", "l")]:
        for width in (1, 2, 3, 4):
            for reverse in (False, True):
                expressions = ["a[K]*b[K]", "h[K]*q[K]", "__builtin_abs(h[K]-q[K])", "a[K]", "v[K]"]
                if reverse:
                    expressions.reverse()
                body = ''.join(f"s+=({accum})({expr.replace('K', f'{width}*i+{j}')});" for j in range(width) for expr in expressions)
                functions.append(f"{accum} mixed_{tag}_{width}_{int(reverse)}(const unsigned char *a,const signed char *b,const short *h,const short *q,const int *v,int n){{{accum} s=13;for(int i=0;i<n;i++){{{body}}}return s;}}")
    for typ, tag in [("short", "h"), ("int", "i"), ("unsigned", "u")]:
        for name, body in [("selects", "if(a[i]>0)s=b[i];if(c[i]>3)s=a[i];"),
                           ("mixed_ops", "s+=a[i];s^=b[i];"),
                           ("convert", "s=(signed char)(s+a[i]);"),
                           ("same_cond", "if(s>0)s=a[i];"),
                           ("constant", "if(a[i]>0)s=-7;")]:
            functions.append(f"{typ} red_{tag}_{name}(const {typ} *a,const {typ} *b,const int *c,int n){{{typ} s=13;for(int i=0;i<n;i++){{{body}}}return s;}}")
    for width in (2, 4, 8):
        body = ''.join(f"s{j}&=a[{width}*i+{j}]>b[{width}*i+{j}];" for j in range(width))
        stores = ''.join(f"d[{j}]=s{j};" for j in range(width))
        decl = ','.join(f"s{j}=1" for j in range(width))
        functions.append(f"void bool_group_{width}(_Bool *d,const int *a,const short *b,int n){{_Bool {decl};for(int i=0;i<n;i++){{{body}}}{stores}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=diamondrapids", "-mprefer-vector-width=512"),
])
def test_mixed_lane_reductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, mixed_source(),
                                    (*flags, "-fno-tree-reassoc"))
    assert "mixed_i_4_1:" in assembly
    assert "bool_group_8:" in assembly
    assert "vect_recog_dot_prod_pattern: detected" in vect
    assert "vect_recog_sad_pattern: detected" in vect
    assert "LOOP VECTORIZED" in vect
