"""Check vector narrowing when x86's vector register types are unavailable."""
import ctypes

import pytest

from test_r1_scalar import compile_library
from test_r3_truncation_shapes import truncation_module
from test_r7_vector_cast_extract import module as casts_module


@pytest.mark.parametrize("features", ["-sse,-sse2,-mmx", "-sse2,+sse,+mmx", "-sse2,+sse,-mmx"])
def test_scalarized_vector_truncation(run_cli, tmp_path, features):
    ir, cases = truncation_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=x86-64", "-mattr="+features,
                          "-verify-machineinstrs")
    buf = ctypes.c_ubyte*256
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32], None
        for seed, index in ((0,0), (173,3)):
            p = bytes((j*19+seed)&255 for j in range(256))
            q = bytes((j*37+seed+3)&255 for j in range(256))
            pp, qq, out = buf(*p), buf(*q), buf(*([0xcc]*256))
            fn(pp, qq, out, index)
            assert bytes(out) == oracle(p,q,index), (name,index,features)
            assert bytes(pp) == p, name
            assert bytes(qq) == q, name
