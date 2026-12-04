"""Vectorizer choices for groups separated by a 64-bit runtime stride."""

import pytest

from test_r1_vectorizer import compile_c


def grouped_gather_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"),
                     ("unsigned", "i"), ("float", "f"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            for kind in ("load", "store", "reverse", "repeat"):
                body = []
                for j in range(width):
                    src = f"i*step+{width-1-j if kind == 'reverse' else j//2 if kind == 'repeat' else j}"
                    dst = f"{width}*i+{j}"
                    if kind == "store":
                        src, dst = dst, src
                    body.append(f"d[{dst}]=a[{src}]+{j+1};")
                functions.append(f"void grouped_{tag}_{width}_{kind}({typ} *restrict d,"
                                 f"const {typ} *restrict a,int n,long step)"
                                 "{for(int i=0;i<n;i++){"+"".join(body)+"}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=128"),
])
def test_long_stride_group_analysis(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, grouped_gather_source(),
        (*flags, "-mgather", "-fno-tree-loop-distribute-patterns",
         "-fno-version-loops-for-strides"))
    assert "grouped_b_4_load:" in assembly
    assert "grouped_d_8_store:" in assembly
    assert "Detected interleaving load" in vect
    assert "LOOP VECTORIZED" in vect
    assert "Vectorizing an unaligned access." in vect

