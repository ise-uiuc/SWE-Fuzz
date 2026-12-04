"""Preserve a scalar conditional store through cc1's GIMPLE C frontend."""

import pytest

from test_r1_vectorizer import compile_c


def conditional_source():
    functions = []
    for typ, tag, size in [("int", "i", 4), ("float", "f", 4),
                           ("unsigned char", "b", 1), ("double", "d", 8)]:
        for variant in ("normal", "invert", "interfere", "constant"):
            select = "cond ? old : val" if variant == "invert" else "cond ? val : old"
            extra = "*ep = val;" if variant == "interfere" else ""
            literal = {"i": "7", "f": "7.0f", "b": "(unsigned char)7", "d": "7.0"}[tag]
            rhs = f"val = {literal};" if variant == "constant" else "val = *ap;"
            functions.append(f"""
__GIMPLE void cond_store_{tag}_{variant}({typ} *restrict d,
 const {typ} *restrict a, const int *restrict m, {typ} *e, int n)
{{
 int i;
 unsigned long off;
 unsigned long moff;
 const {typ} *ap;
 const int *mp;
 {typ} *dp;
 {typ} *ep;
 int mask;
 _Bool cond;
 {typ} old;
 {typ} val;
 {typ} result;
 i = 0;
 goto test;
body:
 off = (unsigned long)i;
 moff = off * 4UL;
 off = off * {size}UL;
 ap = a + off;
 dp = d + off;
 ep = e + off;
 mp = m + moff;
 mask = *mp;
 cond = mask > 0;
 old = *dp;
 {rhs}
 {extra}
 result = {select};
 *dp = result;
 i = i + 1;
test:
 if(i < n) goto body; else goto done;
done:
 return;
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_gimple_conditional_store_patterns(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, conditional_source(),
        ("-fgimple", *flags, "-fno-tree-dse", "-fno-tree-loop-distribute-patterns"))
    assert "cond_store_i_invert:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "vect_recog_cond_store_pattern: detected" in vect
