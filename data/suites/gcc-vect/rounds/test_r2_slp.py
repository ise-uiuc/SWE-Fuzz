"""Drive SLP discovery with expression chains and masked interleaved loads."""

import pytest

from test_r1_vectorizer import compile_c


def chains_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("float", "f")]:
        for op, name in [("+", "sum"), ("*", "prod"), ("^", "xor"), ("|", "or"), ("&", "and")]:
            if typ == "float" and op not in ("+", "*"):
                continue
            for width in (2, 3, 4, 8):
                for variant in range(8):
                    body = []
                    for j in range(width):
                        terms = [f"a[{j}]", f"b[{j}]", f"c[{j}]", f"e[{j}]"]
                        if variant == 1:
                            terms = terms[j % 4:] + terms[:j % 4]
                        elif variant == 2:
                            terms = [f"a[{j}]*b[{j}]", f"c[{j}]*e[{j}]", "x", str(j+1)]
                        elif variant == 3:
                            terms = [f"a[{j}]", f"b[{j}]*b[{j}]", f"c[{j}]", f"e[{j}]*e[{j}]"]
                        elif variant == 4:
                            terms = terms[:3 if j % 2 else 4]
                        expr = op.join(terms)
                        if op == "+" and variant == 5:
                            expr = f"a[{j}]*b[{j}]-c[{j}]*e[{j}]+a[{j}]-x" if j%2 else f"a[{j}]*b[{j}]+c[{j}]*e[{j}]-a[{j}]+x"
                        elif op == "+" and variant == 6:
                            expr = f"x-a[{j}]*b[{j}]-c[{j}]*e[{j}]-a[{j}]"
                        elif op == "+" and variant == 7:
                            expr = f"a[{j}]*b[{j}]+c[{j}]*e[{j}]+x+{j}" if j%2 else f"a[{j}]*b[{j}]+c[{j}]+e[{j}]+x"
                        elif variant >= 5:
                            continue
                        body.append(f"d[{j}]={expr};")
                    if not body:
                        continue
                    loop_body = ''.join(body).replace('[', f'[{width}*i+')
                    functions.append(f"void {tag}_{name}_{width}_{variant}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,const {typ} *restrict c,const {typ} *restrict e,{typ} x,int n){{for(int i=0;i<n;i++){{{loop_body}}}}}")
    functions.append("void bb(unsigned *restrict d,const unsigned *restrict a){d[0]=a[0]+1;d[1]=a[1]+2;d[2]=a[2]+3;d[3]=a[3]+4;}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=haswell", "--param=vect-max-layout-candidates=1"),
])
def test_slp_associative_chains(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, chains_source(),
                                  (*flags, "-ffast-math", "-fno-tree-reassoc"))
    assert "pre-sorted chains of " in vect
    assert "Basic block will be vectorized" in slp
    assert "u_sum_4_1:" in assembly


def masked_source():
    functions = []
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d"), ("unsigned char", "b")]:
        for width in (2, 3, 4, 5, 8):
            for kind in ("reverse", "duplicate", "gap", "split", "conditional"):
                body = []
                for j in range(width):
                    index = width-1-j if kind == "reverse" else (j//2 if kind == "duplicate" else j)
                    stride = width+1 if kind == "gap" else width
                    cond = "m[i]>0" if kind != "split" else f"m[{width}*i+{j}]>0"
                    expr = f"a[{stride}*i+{index}]"
                    if kind == "conditional":
                        body.append(f"d[{width}*i+{j}]={cond}?{expr}:7;")
                    else:
                        body.append(f"if({cond}) d[{width}*i+{j}]={expr}+1;")
                functions.append(f"void mask_{tag}_{width}_{kind}({typ} *restrict d,const {typ} *restrict a,const int *restrict m,int n){{for(int i=0;i<n;i++){{{''.join(body)}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "-mno-gather", "-mno-scatter"),
])
def test_slp_masked_load_groups(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, masked_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "Detected interleaving load" in vect
    assert "MASK_LOAD" in vect
    assert "mask_i_4_reverse:" in assembly
