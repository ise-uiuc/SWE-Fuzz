"""Loop iteration counts can wrap even though a do loop runs at least once."""

import pytest

from test_r1_vectorizer import compile_c


def wrapping_source():
    functions = []
    for count, tag in [("unsigned char", "b"), ("unsigned short", "h"),
                       ("unsigned", "i"), ("unsigned long", "l")]:
        for typ, ttag in [("unsigned char", "b"), ("int", "i"), ("double", "d")]:
            for variant in ("zero", "start", "down", "sum", "groups"):
                init = "start" if variant == "start" else "0"
                step = "i--" if variant == "down" else "i++"
                body = "d[i]=a[i]+3;"
                if variant == "sum":
                    body = "s+=a[i];d[i]=a[i]+1;"
                elif variant == "groups":
                    body = "d[4UL*i]=a[4UL*i]+1;d[4UL*i+1]=a[4UL*i+1]+2;d[4UL*i+2]=a[4UL*i+2]+3;d[4UL*i+3]=a[4UL*i+3]+4;"
                functions.append(f"{typ} wrap_{tag}_{ttag}_{variant}({typ} *restrict d,const {typ} *restrict a,{count} start,{count} end){{{count} i={init};{typ} s=7;do{{{body}{step};}}while(i!=end);return s;}}")
    functions.append(r"""
void end_pointer(int *restrict d,const int *restrict a,const int *end) {
 do { *d++=*a+++1; } while(a!=end);
}
unsigned wrap_u32_sum(const unsigned *a,unsigned n) {
 unsigned s=5,i=0;do{s+=a[i];i++;}while(i!=n);return s;
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fno-tree-loop-ivcanon"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2", "-fvect-cost-model=dynamic"),
])
def test_full_range_iteration_counts(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, wrapping_source(),
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "wrap_b_i_start:" in assembly
    assert "wrap_u32_sum:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Analyzing loop at" in vect
