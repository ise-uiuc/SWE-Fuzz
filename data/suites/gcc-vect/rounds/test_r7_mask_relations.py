"""Preserve relational operations on two comparison masks until loop analysis."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def mask_relation_source():
    functions = []
    for typ, tag, size in [("int", "i", 4), ("double", "d", 8)]:
        for operation, name in [("<", "lt"), ("<=", "le"), (">", "gt"),
                                 (">=", "ge"), ("==", "eq"), ("!=", "ne"),
                                 ("&", "and"), ("|", "or"), ("^", "xor")]:
            for kind in ("masks", "loaded", "external"):
                load = "q = y < z;" if kind == "masks" else "q = *mp;" if kind == "loaded" else "q = flag;"
                zero = "0" if tag == "i" else "0.0"
                functions.append(f"""
__GIMPLE (startwith("loop")) void mask_{tag}_{name}_{kind}(_Bool *restrict d,
 const {typ} *restrict a,const {typ} *restrict b,const _Bool *restrict m,
 int n,_Bool flag,{typ} z)
{{
 int i;
 unsigned long off;
 unsigned long boff;
 const {typ} *ap;
 const {typ} *bp;
 const _Bool *mp;
 _Bool *dp;
 {typ} x;
 {typ} y;
 _Bool p;
 _Bool q;
 _Bool r;
 i = 0;
 goto test;
body:
 boff = (unsigned long) i;
 off = boff * {size}UL;
 ap = a + off;
 bp = b + off;
 mp = m + boff;
 dp = d + boff;
 x = *ap;
 y = *bp;
 p = x > {zero};
 {load}
 r = p {operation} q;
 *dp = r;
 i = i + 1;
test:
 if(i < n) goto body; else goto done;
done:
 return;
}}
""")
    return '\n'.join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_boolean_mask_relations(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, mask_relation_source(),
        ("-fgimple", "-march="+target, "-fno-tree-loop-im",
         "-fno-tree-loop-distribute-patterns"))
    assert "mask_i_le_masks:" in assembly
    assert "mask_d_gt_loaded:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "vect_recog_bool_pattern: detected" in vect


def test_mask_relation_results(run_cli, tmp_path):
    _, _, vect, _ = compile_c(
        run_cli, tmp_path, mask_relation_source(),
        ("-fgimple", "-march=x86-64", "-fPIC", "-fno-tree-loop-im",
         "-fno-tree-loop-distribute-patterns"))
    assert "LOOP VECTORIZED" in vect
    library = tmp_path / "masks.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", str(tmp_path / "output.s"),
                             "-o", str(library)], capture_output=True, text=True,
                            timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    av = [-2, 3, -4, 5] * 24
    bv = [-1, -1, 1, 1] * 24
    mv = [False, True, True, False] * 24
    a = (ctypes.c_int*96)(*av)
    b = (ctypes.c_int*96)(*bv)
    m = (ctypes.c_bool*96)(*mv)
    operators = {
        "lt": lambda p, q: p < q, "le": lambda p, q: p <= q,
        "gt": lambda p, q: p > q, "ge": lambda p, q: p >= q,
        "eq": lambda p, q: p == q, "ne": lambda p, q: p != q,
        "and": lambda p, q: p & q, "or": lambda p, q: p | q,
        "xor": lambda p, q: p ^ q,
    }
    for name, operation in operators.items():
        for kind in ("masks", "loaded", "external"):
            fn = getattr(lib, f"mask_i_{name}_{kind}")
            fn.argtypes = [ctypes.POINTER(ctypes.c_bool), ctypes.POINTER(ctypes.c_int),
                           ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_bool),
                           ctypes.c_int, ctypes.c_bool, ctypes.c_int]
            fn.restype = None
            for n in (0, 1, 7, 16, 31, 65):
                output = (ctypes.c_bool*96)(*([True]*96))
                fn(output, a, b, m, n, True, 0)
                qv = [x < 0 for x in bv] if kind == "masks" else mv if kind == "loaded" else [True]*96
                expected = [operation(av[i] > 0, qv[i]) for i in range(n)]
                assert list(output) == expected + [True]*(96-n), (name, kind, n)
