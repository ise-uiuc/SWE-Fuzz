"""Associative reduction trees with signed/unsigned conversions on cycles."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def wrapping_source():
    functions = []
    for signed, unsigned, tag in [("int", "unsigned", "i"),
                                   ("long long", "unsigned long long", "l"),
                                   ("short", "unsigned short", "h")]:
        for width in (2, 3, 4):
            for op, name in [("+", "add"), ("*", "mul"), ("^", "xor"),
                              ("&", "and"), ("|", "or")]:
                for variant in ("tree", "constant", "external", "mixed"):
                    terms = [f"a[{width}*i+{j}]" for j in range(width)]
                    if variant == "constant":
                        terms.append("3")
                    if variant == "external":
                        terms.append("bias")
                    expr = op.join(terms)
                    if variant == "mixed":
                        expr = f"({terms[0]}+{terms[1]})^{terms[-1]}"
                    functions.append(f"{signed} wrap_{tag}_{width}_{name}_{variant}(const {unsigned} *a,int n,{unsigned} bias){{{signed} s=7;for(int i=0;i<n;i++)s=({signed})(({unsigned})s {op} ({expr}));return s;}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-forwprop", "-fno-tree-dominator-opts"),
])
def test_wrapping_reduction_trees(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, wrapping_source(), (*flags, "-fno-tree-reassoc"))
    assert "wrap_i_4_add_tree:" in assembly
    assert "wrap_l_4_xor_external:" in assembly
    assert "Starting SLP discovery of reduction chain for" in vect
    assert "LOOP VECTORIZED" in vect


def test_wrapping_chain_results(run_cli, tmp_path):
    _, _, vect, _ = compile_c(run_cli, tmp_path, wrapping_source(),
                              ("-march=x86-64", "-fno-tree-reassoc", "-fPIC"))
    assert "LOOP VECTORIZED" in vect
    library = tmp_path / "chains.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", str(tmp_path / "output.s"),
                             "-o", str(library)], capture_output=True, text=True,
                            timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    values = [(j*0x9e3779b9+0xfedcba98) & 0xffffffff for j in range(600)]
    source = (ctypes.c_uint*600)(*values)
    for width in (2, 3, 4):
        for op in ("add", "mul", "xor", "and", "or"):
            fn = getattr(lib, f"wrap_i_{width}_{op}_tree")
            fn.argtypes = [ctypes.POINTER(ctypes.c_uint), ctypes.c_int, ctypes.c_uint]
            fn.restype = ctypes.c_int
            for n in (0, 1, 3, 7, 16, 65):
                expected = 7
                for value in values[:width*n]:
                    if op == "add":
                        expected += value
                    elif op == "mul":
                        expected *= value
                    elif op == "xor":
                        expected ^= value
                    elif op == "and":
                        expected &= value
                    else:
                        expected |= value
                    expected &= 0xffffffff
                assert fn(source, n, 0) == ctypes.c_int(expected).value, (width, op, n)
