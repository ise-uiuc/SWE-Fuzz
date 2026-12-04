"""Masked load permutations with interior holes and padding in scalar types."""

import pytest

from test_r1_vectorizer import compile_c


def masked_gap_source():
    functions = []
    types = [("int", "i"), ("unsigned char", "b"), ("double", "d"),
             ("unsigned _BitInt(15)", "up"), ("signed _BitInt(15)", "sp")]
    layouts = [(4, (0, 2)), (8, (0, 1, 4, 6)), (8, (0, 2, 3, 5, 7)),
               (16, (0, 3, 4, 7, 8, 11, 12, 15))]
    for typ, tag in types:
        for stride, positions in layouts:
            width = len(positions)
            for variant in ("reverse", "shared", "different", "load", "select"):
                body = []
                for j, pos in enumerate(reversed(positions)):
                    cond = f"m[{width}*i+{j}]" if variant == "different" else "m[i]"
                    dest = f"d[{width}*i+{j}]"
                    value = f"a[{stride}*i+{pos}]"
                    if variant == "shared":
                        value = f"a[{stride}*i+{positions[j//2]}]"
                    if variant == "select":
                        body.append(f"{dest}={cond}?{value}:7;")
                    elif variant == "load":
                        body.append(f"{typ} v{j}={cond}?{value}:0;{dest}=v{j};")
                    else:
                        body.append(f"if({cond}){dest}={value};")
                functions.append(f"void holes_{tag}_{stride}_{width}_{variant}({typ} *restrict d,const {typ} *restrict a,const unsigned char *restrict m,long n){{for(long i=0;i<n;i++){{{''.join(body)}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mno-gather",
     "-mno-scatter", "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "-mprefer-vector-width=128",
     "--param=vect-max-layout-candidates=1"),
])
def test_masked_load_holes_and_padding(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, masked_gap_source(),
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "holes_sp_16_8_select:" in assembly
    assert "holes_i_8_5_different:" in assembly
    assert "Detected interleaving load" in vect
    assert "MASK_LOAD" in vect
    assert "SLP build failed." in vect
    assert "unsupported SLP instances" in vect
    if "-march=haswell" in flags:
        assert "LOOP VECTORIZED" in vect
    else:
        assert "vectorized 0 loops in function" in vect
