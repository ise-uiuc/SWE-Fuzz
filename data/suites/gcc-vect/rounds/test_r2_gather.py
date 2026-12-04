"""Indirect memory references with unequal data and offset vector sizes."""

import pytest

from test_r1_vectorizer import compile_c


def indirect_source():
    functions = []
    types = [("signed char", "b"), ("short", "h"), ("int", "i"),
             ("long long", "l"), ("float", "f"), ("double", "d"),
             ("_Bool", "bool"), ("unsigned _BitInt(7)", "bit7"),
             ("unsigned _BitInt(31)", "bit31")]
    for typ, tag in types:
        for index, itag in [("int", "i"), ("unsigned", "u"), ("long", "l"), ("unsigned long", "ul")]:
            for scale in (1, 3, 16):
                for kind in ("gather", "scatter", "mgather", "mscatter"):
                    offset = f"{scale}*ix[i]"
                    body = f"d[i]=a[{offset}]+1;" if kind.endswith("gather") else f"d[{offset}]=a[i]+1;"
                    if kind.startswith("m"):
                        body = "if(m[i]>0) " + body
                    functions.append(f"void {kind}_{tag}_{itag}_{scale}({typ} *restrict d,const {typ} *restrict a,const {index} *restrict ix,const int *restrict m,int n){{\n#pragma GCC ivdep\nfor(int i=0;i<n;i++){{{body}}}}}")
    functions.append(r"""
struct __attribute__((packed)) item { char pad; int value; };
void packed_gather(int *restrict d,const struct item *restrict a,const int *restrict ix,int n){for(int i=0;i<n;i++)d[i]=a[ix[i]].value+1;}
void pointers(int *restrict d,const int *const *restrict a,int n){for(int i=0;i<n;i++)d[i]=*a[i]+1;}
void pointer_scatter(int *const *restrict d,const int *restrict a,int n){
#pragma GCC ivdep
for(int i=0;i<n;i++)*d[i]=a[i]+1;}
void byte_base(int *restrict d,const char *restrict a,const int *restrict ix,int n){for(int i=0;i<n;i++)d[i]=*(const int *)(a+ix[i])+1;}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mno-gather", "-mno-scatter"),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=0"),
])
def test_indirect_memory_widths(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, indirect_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "vect_analyze_data_refs" in vect
    assert "gather_i_i_1:" in assembly
    assert "scatter_l_i_3:" in assembly
    if "-mno-gather" in flags or "-march=x86-64" in flags:
        assert "not vectorized:" in vect
    assert "unsupported vector types for emulated gather" in vect
