"""Struct members make array dependences conditional on whole-object aliasing."""

import pytest

from test_r1_vectorizer import compile_c


def object_source():
    functions = []
    for typ, tag in [("int", "i"), ("float", "f"), ("short", "h")]:
        st = f"block_{tag}"
        functions.append(f"struct {st} {{{typ} v[256];{typ} w[256];}};")
        for distance in (1, 2, 4, 8, 16):
            for variant in ("plain", "reverse", "multiple", "safelen", "outer"):
                index = "255-i" if variant == "reverse" else "i"
                body = f"a->v[{index}]=b->v[{index}-{distance}]+1;"
                if variant == "multiple":
                    body += f"a->w[{index}]=b->w[{index}-{distance}]+b->v[{index}-{distance}]+2;"
                pragma = "\n#pragma omp simd safelen(4)\n" if variant == "safelen" else ""
                loop = f"{pragma}for(int i={distance};i<128;i++){{{body}}}"
                if variant == "outer":
                    loop = f"for(int j=0;j<n;j++,a++,b++){{{loop}}}"
                functions.append(f"void object_{tag}_{distance}_{variant}(struct {st} *a,const struct {st} *b,int n){{{loop}}}")
    functions.append(r"""
struct one {int data[256];};
void dynamic_fields(struct one *a,const struct one *b,int n,int k) {
 for(int i=0;i<n;i++)a->data[i]=b->data[i+k]+1;
}
struct container {struct one x,y;};
void nested_fields(struct container *a,const struct container *b,int n) {
 for(int i=4;i<n;i++){a->x.data[i]=b->x.data[i-4]+1;a->y.data[i]=b->y.data[i-4]+2;}
}
void self_fields(struct container *a,int n) {
 for(int i=4;i<n;i++){a->x.data[i]=a->y.data[i-4]+1;a->y.data[i]=a->x.data[i-4]+2;}
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fvect-cost-model=dynamic"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-strict-aliasing"),
])
def test_conditional_struct_array_dependences(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, object_source(),
        (*flags, "-fopenmp-simd", "-fno-tree-loop-distribute-patterns",
         "-fno-tree-loop-distribution", "-fno-tree-sra",
         "--param=max-completely-peel-times=0"))
    assert "object_i_16_multiple:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "versioning for alias required" in vect
    if "-fno-strict-aliasing" not in flags:
        assert "have different addresses" in vect
