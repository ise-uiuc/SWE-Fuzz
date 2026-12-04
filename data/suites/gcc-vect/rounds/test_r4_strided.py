"""Runtime strides in interleaved groups, including smaller load subchains."""

import pytest

from test_r1_vectorizer import compile_c


def strided_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"), ("double", "d")]:
        for width in (2, 3, 4, 6, 8, 16):
            for kind in ("copy", "reverse", "repeat", "subchain", "store"):
                body = []
                for j in range(width):
                    pos = width-1-j if kind == "reverse" else j//2 if kind == "repeat" else j
                    src = f"i*step+{pos}"
                    dst = f"{width}*i+{j}"
                    if kind == "subchain":
                        src = f"i*step+{j+width}"
                    elif kind == "store":
                        src, dst = dst, src
                    body.append(f"d[{dst}]=a[{src}]+{j+1};")
                functions.append(f"void stride_{tag}_{width}_{kind}({typ} *restrict d,const {typ} *restrict a,int n,int step){{for(int i=0;i<n;i++){{{''.join(body)}}}}}")
    functions.append(r"""
void stride_alias(int *d,const int *a,int n,int step) {
 for(int i=0;i<n;i++){d[i*step]=a[i*step+8]+1;d[i*step+1]=a[i*step+9]+2;}
}
void stride_masked(int *restrict d,const int *restrict a,const int *restrict m,int n,int step) {
 for(int i=0;i<n;i++)if(m[i]){d[2*i]=a[i*step]+1;d[2*i+1]=a[i*step+1]+2;}
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-mno-gather"),
    ("-march=icelake-server", "-mno-gather", "-mno-scatter", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fvect-cost-model=dynamic"),
])
def test_runtime_stride_groups(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, strided_source(),
                                    (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "stride_i_16_subchain:" in assembly
    assert "stride_alias:" in assembly
    assert "Detected interleaving load" in vect
    assert "LOOP VECTORIZED" in vect
    assert "versioning for alias required" in vect
