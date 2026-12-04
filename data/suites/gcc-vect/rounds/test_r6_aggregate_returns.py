"""SLP roots in aggregate returns, union views and scalar bit fields."""

import pytest

from test_r1_vectorizer import compile_c


def aggregate_source():
    functions = []
    for typ, tag in [("float", "f"), ("double", "d"), ("int", "i"),
                     ("short", "h"), ("unsigned char", "b")]:
        for width in (2, 3, 4, 5, 8, 16):
            struct = f"result_{tag}_{width}"
            functions.append(f"struct {struct} {{{typ} x[{width}];}};")
            for kind in ("add", "permute", "split", "splat", "loop"):
                expressions = []
                for j in range(width):
                    index = width - 1 - j if kind == "permute" else j
                    value = f"a[{index}]+b[{j}]"
                    if kind == "split":
                        value = f"a[{j}]*b[{j}]" if j % 2 else f"a[{j}]+b[{j}]"
                    elif kind == "splat":
                        value = f"a[0]+{j+1}"
                    expressions.append(f"r.x[{j}]={value};")
                body = "".join(expressions)
                if kind == "loop":
                    body = f"for(int j=0;j<{width};j++)r.x[j]=a[j]+b[j];"
                functions.append(f"struct {struct} ret_{tag}_{width}_{kind}(const {typ} *a,const {typ} *b){{struct {struct} r;{body}return r;}}")
    functions.append(r"""
union pun { unsigned i[4]; float f[4]; };
union pun return_pun(const float *a) {
  union pun r; for(int i=0;i<4;i++)r.f[i]=a[i]+1;return r;
}
struct bits { unsigned a:8,b:8,c:8,d:8; };
struct bits return_bits(const unsigned *a) {
  struct bits r={a[0]+1,a[1]+2,a[2]+3,a[3]+4};return r;
}
struct pair { long a,b; };
struct pair return_pair(const long *a,const long *b) {
  struct pair r={a[0]+b[0],a[1]+b[1]};return r;
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fvect-cost-model=dynamic"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-m32", "-march=pentium4", "-msse2", "-mfpmath=sse"),
])
def test_slp_aggregate_result_roots(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(
        run_cli, tmp_path, aggregate_source(),
        (*flags, "-fno-tree-loop-vectorize", "-fno-tree-sra"))
    assert "return_pair:" in assembly
    assert "ret_b_16_loop:" in assembly
    assert "Basic block will be vectorized" in slp
    assert ";; Function return_pun " in slp
