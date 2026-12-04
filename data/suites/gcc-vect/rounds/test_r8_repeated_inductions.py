"""Distinct induction PHIs with repeating initial values and step vectors."""

import pytest

from test_r1_vectorizer import compile_c


def repeated_source():
    functions = []
    for typ, tag, size in [("unsigned", "u", 4), ("float", "f", 4), ("double", "d", 8)]:
        for width in (8, 16, 32):
            for period in (1, 2, 4, 8):
                for kind in ("same", "steps", "inits"):
                    declarations = "\n".join(f"{typ} x{j};" for j in range(width))
                    declarations += f"\nint i;unsigned long off;unsigned long offj;{typ} *dp;\n"
                    initial = "\n".join(
                        f"x{j}=s{j % period if kind != 'inits' else j % 8};"
                        for j in range(width))
                    body = "".join(
                        f"offj=off+{j*size}UL;dp=d+offj;*dp=x{j};"
                        f"x{j}=x{j}+k{j % period if kind == 'steps' else 0};\n"
                        for j in range(width))
                    args = ",".join(f"{typ} s{j}" for j in range(8))
                    args += "," + ",".join(f"{typ} k{j}" for j in range(8))
                    functions.append(
                        f"__GIMPLE (startwith(\"loop\")) void repeat_{tag}_{width}_{period}_{kind}"
                        f"({typ} *d,int n,{args}){{{declarations}{initial}\ni=0;goto test;\n"
                        f"body:off=(unsigned long)i;off=off*{width*size}UL;\n"
                        + body + "i=i+1;test:if(i<n)goto body;else goto done;"
                        "done:return;}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_repeated_induction_vector_chunks(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, repeated_source(),
        ("-fgimple", "-march="+target, "-ffast-math", "-fno-tree-fre",
         "-fno-tree-pre", "-fno-tree-dominator-opts", "-fno-tree-forwprop"))
    assert "repeat_u_32_4_steps:" in assembly
    assert "reusing " in vect
    assert "SLP induction IVs for " in vect
    assert "LOOP VECTORIZED" in vect
