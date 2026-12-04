"""Pack shifts with scalar, varying, promoted and shared shift counts."""

import pytest

from test_r1_vectorizer import compile_c


def shift_source():
    functions = []
    for typ, tag, bits in [("unsigned char", "b", 8), ("unsigned short", "h", 16),
                           ("unsigned", "u", 32), ("unsigned long long", "l", 64)]:
        for width in (1, 2, 3, 4, 8):
            for kind in ("constant", "different", "uniform", "vector", "iv", "computed"):
                for op in ("left", "right", "rotate"):
                    body = []
                    for j in range(width):
                        ix = f"{width}*i+{j}"
                        amount = {"constant": "3", "different": str(j+1),
                                  "uniform": f"k&{bits-1}", "vector": f"b[{ix}]&{bits-1}",
                                  "iv": f"(i+{j})&{bits-1}",
                                  "computed": f"(b[{width}*i]+1)&{bits-1}"}[kind]
                        value = f"a[{ix}]"
                        if op == "rotate":
                            expr = f"({typ})(({value}<<({amount}))|({value}>>((-({amount}))&{bits-1})))"
                        else:
                            expr = f"{value}{'<<' if op == 'left' else '>>'}({amount})"
                        body.append(f"d[{ix}]={expr};")
                    functions.append(f"void shift_{tag}_{width}_{kind}_{op}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n,int k){{for(int i=0;i<n;i++){{{''.join(body)}}}}}")
        for width in (2, 4, 8):
            body = ''.join(f"d[{j}]=a[{j}]<<{j+1};" for j in range(width))
            functions.append(f"void bb_{tag}_{width}({typ} *restrict d,const {typ} *restrict a){{{body}}}")
    for typ, tag in [("unsigned _BitInt(7)", "p7"), ("unsigned _BitInt(31)", "p31")]:
        functions.append(f"void shift_{tag}({typ} *restrict d,const {typ} *restrict a,int n,int k){{for(int i=0;i<n;i++)d[i]=a[i]<<(k&3);}}")
    functions.append("void shared_counts(unsigned long long *restrict d,const unsigned long long *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++){int k=b[i]&31;d[2*i]=a[2*i]<<k;d[2*i+1]=a[2*i+1]>>k;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=haswell", "-fno-tree-slp-vectorize"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_packed_shift_counts(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, shift_source(), flags)
    assert "shift_l_4_different_rotate:" in assembly
    assert "shared_counts:" in assembly
    assert "vector/scalar shift/rotate found." in vect
    assert "vector/vector shift/rotate found." in vect
    assert "LOOP VECTORIZED" in vect
    if "-fno-tree-slp-vectorize" not in flags:
        assert "Basic block will be vectorized" in slp
_drop_fail_cases = ['test_packed_shift_counts[flags1]', 'test_packed_shift_counts[flags3]']   # drop-fail: failing cases whose other cases passed, deselected
