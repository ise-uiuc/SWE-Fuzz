"""Direct and indirect vector conversions across integer and floating modes."""

import pytest

from test_r1_vectorizer import compile_c


def conversion_source():
    types = [("signed char", "b"), ("unsigned char", "ub"), ("short", "h"),
             ("unsigned short", "uh"), ("int", "i"), ("unsigned", "u"),
             ("long long", "l"), ("unsigned long long", "ul"),
             ("_Float16", "f16"), ("float", "f"), ("double", "d"),
             ("signed _BitInt(15)", "p15"), ("unsigned _BitInt(31)", "p31")]
    functions = []
    for src, stag in types:
        for dst, dtag in types:
            if src == dst:
                continue
            for kind in ("direct", "range"):
                expr = "a[i]" if kind == "direct" else "(a[i]<0?0:a[i]>63?63:a[i])"
                functions.append(f"void cvt_{stag}_{dtag}_{kind}({dst} *restrict d,const {src} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({dst}){expr};}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=sapphirerapids", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-slp-vectorize"),
    ("-march=x86-64", "-fno-trapping-math", "-fno-math-errno"),
    ("-march=haswell", "-ffast-math"),
])
def test_vector_conversion_modes(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, conversion_source(),
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "cvt_ul_f16_range:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "conversion not supported by target." in vect
    assert "type conversion from _BitInt unsupported" in vect
