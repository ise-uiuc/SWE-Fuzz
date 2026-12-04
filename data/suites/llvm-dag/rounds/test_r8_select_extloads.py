"""Selects of legal scalar extloads with differing MMO properties."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed
from test_r2_memory_chains import aligned_bytes


def module():
    definitions, cases = [], []
    for bits in (8, 16, 32):
        for wide in (32, 64):
            if bits >= wide:
                continue
            for extension in ("zext", "sext"):
                for mode in ("plain", "both_invariant", "left_invariant",
                             "right_invariant", "deref_left", "deref_right",
                             "deref_both", "mixed_extension", "dependent",
                             "freeze", "unequal_align"):
                    name = f"r8_selectload_{len(cases)}"
                    pa = " dereferenceable(64)" if mode in ("deref_left", "deref_both") else ""
                    qa = " dereferenceable(64)" if mode in ("deref_right", "deref_both") else ""
                    lmd = ", !invariant.load !0" if mode in ("left_invariant", "both_invariant") else ""
                    rmd = ", !invariant.load !0" if mode in ("right_invariant", "both_invariant") else ""
                    second_ext = "sext" if mode == "mixed_extension" and extension == "zext" else "zext" if mode == "mixed_extension" else extension
                    body = [f"%a = load i{bits}, ptr %p, align {bits//8}{lmd}",
                            f"%b = load i{bits}, ptr %q, align {1 if mode == 'unequal_align' else bits//8}{rmd}",
                            f"%left = {extension} i{bits} %a to i{wide}",
                            f"%right = {second_ext} i{bits} %b to i{wide}"]
                    if mode == "dependent":
                        body.append(f"%c = icmp eq i{bits} %a, 0")
                    else:
                        body.append("%c = icmp ne i32 %condition, 0")
                    if mode == "freeze":
                        body.append("%f = freeze i1 %c")
                    body += [f"%r = select i1 {'%f' if mode == 'freeze' else '%c'}, i{wide} %left, i{wide} %right",
                             f"store i{wide} %r, ptr %out, align 1", "ret void"]
                    definitions.append(f"define void @{name}(ptr{pa} %p, ptr{qa} %q, ptr %out, i32 %condition) {{\n" + "\n".join(body) + "\n}")
                    cases.append((name,bits,wide,extension,second_ext,mode))
    return "!0 = !{}\n" + "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell",
                                      "-combiner-topological-sorting=true")])
def test_extload_select_metadata(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    outty = ctypes.c_ubyte*16
    for name,bits,wide,extension,second_ext,mode in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32],None
        full = (1 << bits)-1
        for a,b in ((0,full),(full,1),(1 << (bits-1),full//3)):
            pb,p = aligned_bytes(a.to_bytes(bits//8,"little")+bytes(64-bits//8))
            qb,q = aligned_bytes(b.to_bytes(bits//8,"little")+bytes(64-bits//8))
            for condition in (0,1):
                out = outty(*([0xcd]*16))
                fn(p,q,out,condition)
                left = (a == 0) if mode == "dependent" else bool(condition)
                value,ext = (a,extension) if left else (b,second_ext)
                if ext == "sext":
                    value = signed(value,bits)
                expected = (value & ((1 << wide)-1)).to_bytes(wide//8,"little")
                assert bytes(out) == expected+bytes([0xcd])*(16-len(expected)), (name,condition)
