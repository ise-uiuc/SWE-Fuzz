"""Last-match reductions with decreasing, negative and extremal inductions."""

import pytest

from test_r1_vectorizer import compile_c


def decreasing_source():
    functions = []
    for typ, tag, initial in [("int", "i", ("-100", "-1", "0", "100",
                                            "2147483647", "(-2147483647-1)")),
                              ("long long", "l", ("-100LL", "100LL",
                               "9223372036854775807LL", "(-9223372036854775807LL-1)"))]:
        for j, start in enumerate(initial):
            for step in (-3, -1, 1, 3):
                # Avoid signed overflow at the extrema.
                if ("2147483647" in start or "9223372036854775807" in start):
                    if (start.startswith("(") and step < 0) or (not start.startswith("(") and step > 0):
                        continue
                name = f"last_{tag}_{j}_{str(step).replace('-', 'm')}"
                functions.append(f"""
{typ} {name}(const int *a,int n) {{
  {typ} x={start},s=17;
  if(n>31)n=31;
  for(int i=0;i<n;i++,x+={step})if(a[i]>0)s=x;
  return s;
}}
""")
    for tag, expr in [("load", "a[j][i]"), ("cmp", "a[j][i]>b[j][i]"),
                      ("mixed", "a[j][i] && b[j][i]>3")]:
        for op in ("&", "|", "^"):
            name = {"&": "all", "|": "any", "^": "parity"}[op]
            functions.append(f"""
void nested_{tag}_{name}(_Bool *restrict d,const _Bool (*restrict a)[128],
                        const int (*restrict b)[128],int n,int m) {{
  for(int i=0;i<n;i++){{_Bool s=1;for(int j=0;j<m;j++)s{op}={expr};d[i]=s;}}
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_conditional_decreasing_inductions(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, decreasing_source(),
        ("-march="+target, "-fno-tree-loop-distribute-patterns",
         "-fno-loop-interchange", "--param=max-completely-peel-times=0"))
    assert "last_i_0_m3:" in assembly
    assert "nested_mixed_parity:" in assembly
    section = vect.split(";; Function last_i_0_m3 ", 1)[1].split(";; Function ", 1)[0]
    assert "condition expression based on integer induction." in section
    assert "LOOP VECTORIZED" in section

