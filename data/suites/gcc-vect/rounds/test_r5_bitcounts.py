"""Bit counts with promotions, nonstandard precision and defined zero cases."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def bitcount_source():
    functions = []
    types = [("unsigned char", "b", 8), ("unsigned short", "h", 16),
             ("unsigned", "u", 32), ("unsigned long long", "l", 64),
             ("unsigned _BitInt(7)", "p7", 7),
             ("unsigned _BitInt(15)", "p15", 15),
             ("unsigned _BitInt(31)", "p31", 31),
             ("unsigned _BitInt(63)", "p63", 63)]
    for typ, tag, bits in types:
        for operation in ("clz", "ctz", "popcount", "ffs"):
            expressions = [("promoted", f"__builtin_{operation}ll(a[i])")]
            if operation == "popcount":
                expressions.append(("generic", "__builtin_popcountg(a[i])"))
            elif operation != "ffs":
                expressions += [(f"zero_{str(zero).replace('-', 'neg')}",
                                 f"__builtin_{operation}g(a[i],{zero})")
                                for zero in (-1, 0, bits, 13)]
                expressions += [(f"wide_zero_{zero}",
                                 f"__builtin_{operation}g((unsigned long long)a[i],{zero})")
                                for zero in sorted({bits, 64})]
            for variant, expr in expressions:
                functions.append(f"void count_{tag}_{operation}_{variant}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({typ}){expr};}}")
                if tag in ("u", "l"):
                    functions.append(f"{typ} sum_{tag}_{operation}_{variant}(const {typ} *a,int n){{{typ} s=0;for(int i=0;i<n;i++)s+=({typ}){expr};return s;}}")
    for typ, tag in [("signed char", "sb"), ("short", "sh"), ("int", "si")]:
        for op in ("ctz", "clz", "ffs", "popcount"):
            functions.append(f"void signed_{tag}_{op}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=({typ})__builtin_{op}ll(a[i]);}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mno-avx512cd", "-mprefer-vector-width=512"),
    ("-march=diamondrapids", "-mprefer-vector-width=512"),
])
def test_bitcount_zero_and_precision_patterns(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, bitcount_source(), flags)
    assert "count_p63_ctz_zero_neg1:" in assembly
    assert "count_b_popcount_generic:" in assembly
    if "-march=haswell" in flags:
        assert "not vectorized: relevant stmt not supported:" in vect
        assert "__builtin_clzll" in vect
    else:
        assert "LOOP VECTORIZED" in vect
        assert "vec_recog_popcount_clz_ctz_ffs_pattern: detected" in vect


def test_defined_zero_bitcount_results(run_cli, tmp_path):
    _, _, vect, _ = compile_c(run_cli, tmp_path, bitcount_source(),
                            ("-march=x86-64", "-fPIC"))
    assert "vectorized 0 loops in function" in vect
    library = tmp_path / "counts.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", "-fPIC",
                             str(tmp_path / "output.s"), "-o", str(library)],
                            capture_output=True, text=True, timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    values = [0, 1, 2, 3, 4, 16, 31, 128, 255, 256, 65535, 1 << 31,
              (1 << 32)-1] * 4
    source = (ctypes.c_uint * len(values))(*values)
    for operation in ("clz", "ctz"):
        for zero in (-1, 0, 32, 13):
            key = str(zero).replace("-", "neg")
            fn = getattr(lib, f"count_u_{operation}_zero_{key}")
            fn.argtypes = [ctypes.POINTER(ctypes.c_uint),
                           ctypes.POINTER(ctypes.c_uint), ctypes.c_int]
            fn.restype = None
            for count in (0, 1, 3, 7, 16, 31, len(values)):
                out = (ctypes.c_uint * len(values))(*([0xABCDE] * len(values)))
                fn(out, source, count)
                expected = [(zero if value == 0 else
                             32-value.bit_length() if operation == "clz" else
                             (value & -value).bit_length()-1) & 0xFFFFFFFF
                            for value in values[:count]]
                assert list(out) == expected + [0xABCDE]*(len(values)-count)
