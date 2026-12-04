"""Bitfield tests on early-exit paths and speculative-load page limits."""

import pytest

from test_r1_vectorizer import compile_c


def early_fields_source():
    functions = []
    for typ, tag, bits in [("unsigned", "i", 32),
                           ("unsigned long long", "l", 64)]:
        for width in (1, 7, 15):
            for offset in (0, 3):
                for signed in (False, True):
                    key = f"{tag}_{width}_{offset}_{int(signed)}"
                    fieldtype = typ.replace("unsigned", "signed") if signed else typ
                    prefix = f"{typ} low:{offset};" if offset else ""
                    functions.append(f"union word_{key}{{{typ} word;struct{{{prefix}{fieldtype} field:{width};{typ} high:{bits-width-offset};}} part;}};")
                    for kind in ("zero", "positive", "variable", "uncounted"):
                        condition = {"zero": "u.part.field==0", "positive": "u.part.field>1",
                                     "variable": "u.part.field==value", "uncounted": "u.part.field==0"}[kind]
                        loop = "for(;i<n;i++)" if kind != "uncounted" else "for(;;i++)"
                        functions.append(f"unsigned find_{key}_{kind}(const {typ} *a,unsigned n,int value){{unsigned i=0;{loop}{{union word_{key} u;u.word=a[i];if({condition})break;}}return i;}}")
    for stride in (1, 2, 3, 4, 8):
        for kind in ("plain", "known", "permute"):
            src = "local" if kind == "known" else "a"
            decl = "extern int local[4096];" if kind == "known" else ""
            index = f"{stride}*i" if kind != "permute" else f"{stride}*i+{stride-1}"
            functions.append(f"{decl}\nunsigned search_{stride}_{kind}(const int *a,unsigned n,int x){{unsigned i=0;for(;i<n;i++){{if({src}[{index}]==x)break;}}return i;}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "--param=min-pagesize=1"),
    ("-march=icelake-server", "--param=min-pagesize=1"),
])
def test_early_bitfield_comparisons(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, early_fields_source(), flags)
    assert "find_l_15_3_1_variable:" in assembly
    assert "bitfield_ref pattern" in vect
    assert "loop contains multiple exits" in vect
    if "--param=min-pagesize=1" in flags:
        assert "may exceed page size." in vect
    else:
        assert "LOOP VECTORIZED" in vect
