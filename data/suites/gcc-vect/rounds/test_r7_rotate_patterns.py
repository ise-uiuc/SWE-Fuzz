"""C23 rotates retain narrow operand types, unlike promoted C shifts."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def rotate_source():
    functions = []
    for typ, tag, bits in [("unsigned char", "b", 8), ("unsigned short", "h", 16),
                           ("unsigned", "i", 32), ("unsigned long long", "l", 64),
                           ("unsigned _BitInt(15)", "p", 15)]:
        for direction in ("left", "right"):
            for count_type, ctag in [("unsigned char", "b"), ("unsigned", "i"),
                                      ("unsigned long long", "l")]:
                for kind in ("uniform", "varying", "constant", "iv"):
                    count = {"uniform": "k", "varying": "b[i]", "constant": "3",
                             "iv": "(unsigned)i"}[kind]
                    name = f"rot_{tag}_{direction}_{ctag}_{kind}"
                    expr = f"__builtin_stdc_rotate_{direction}(a[i],{count})"
                    functions.append(f"void {name}({typ} *restrict d,const {typ} *restrict a,const {count_type} *restrict b,int n,{count_type} k){{for(int i=0;i<n;i++)d[i]={expr};}}")
            for width in (2, 4, 8):
                body = ''.join(f"d[{j}]=__builtin_stdc_rotate_{direction}(a[{j}],b[{j}]);" for j in range(width))
                functions.append(f"void bb_rot_{tag}_{direction}_{width}({typ} *restrict d,const {typ} *restrict a,const unsigned *restrict b){{{body}}}")
    for typ, tag in [("unsigned short", "h"), ("unsigned", "i"),
                     ("unsigned long long", "l")]:
        for expr, name in [("a[i]", "plain"), ("a[i]+k", "add"),
                           ("a[i]&65535", "mask"), ("a[i]>>7", "shift")]:
            functions.append(f"void swap_{tag}_{name}(unsigned short *restrict d,const {typ} *restrict a,int n,unsigned k){{for(int i=0;i<n;i++)d[i]=__builtin_bswap16({expr});}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=x86-64", "-fno-tree-forwprop"),
])
def test_narrow_rotate_patterns(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, rotate_source(), flags)
    assert "rot_b_right_l_varying:" in assembly
    assert "swap_i_add:" in assembly
    assert "vect_recog_rotate_pattern: detected" in vect
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp


def test_rotate_modulo_precision_results(run_cli, tmp_path):
    _, _, vect, _ = compile_c(run_cli, tmp_path, rotate_source(),
                              ("-march=x86-64", "-fPIC"))
    assert "LOOP VECTORIZED" in vect
    library = tmp_path / "rotates.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", str(tmp_path / "output.s"),
                             "-o", str(library)], capture_output=True, text=True,
                            timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    for tag, scalar, bits in [("b", ctypes.c_ubyte, 8),
                              ("h", ctypes.c_ushort, 16),
                              ("i", ctypes.c_uint, 32),
                              ("l", ctypes.c_ulonglong, 64)]:
        mask = (1 << bits)-1
        values = [((i+1)*0x9e3779b97f4a7c15) & mask for i in range(96)]
        counts = [0, 1, bits-1, bits, bits+1, 255, 256, 65535] * 12
        source = (scalar * 96)(*values)
        shifts = (ctypes.c_uint * 96)(*counts)
        for direction in ("left", "right"):
            fn = getattr(lib, f"rot_{tag}_{direction}_i_varying")
            fn.argtypes = [ctypes.POINTER(scalar), ctypes.POINTER(scalar),
                           ctypes.POINTER(ctypes.c_uint), ctypes.c_int, ctypes.c_uint]
            fn.restype = None
            for n in (0, 1, 7, 16, 31, 65):
                output = (scalar * 96)(*([mask]*96))
                fn(output, source, shifts, n, 0)
                expected = []
                for value, count in zip(values[:n], counts[:n]):
                    shift = count % bits
                    if direction == "right":
                        shift = (-shift) % bits
                    expected.append(((value << shift) | (value >> ((-shift) % bits))) & mask)
                assert list(output) == expected + [mask]*(96-n), (tag, direction, n)
