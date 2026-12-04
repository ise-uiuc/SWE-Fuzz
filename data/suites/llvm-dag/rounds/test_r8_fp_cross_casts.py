"""Copysign bitcasts and reciprocal square roots across FP widths."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for src, dst in (("float", "double"), ("double", "float"),
                     ("half", "float"), ("half", "double"),
                     ("float", "half"), ("double", "half")):
        bits = {"half": 16, "float": 32, "double": 64}
        for n in (1, 4, 8):
            def ty(t):
                return t if n == 1 else f"<{n} x {t}>"
            def const(t, x):
                return str(float(x)) if n == 1 else "<" + ", ".join(f"{t} {float(x)}" for _ in range(n)) + ">"
            def suffix(t):
                return ("" if n == 1 else f"v{n}") + f"f{bits[t]}"
            cast = "fpext" if bits[src] < bits[dst] else "fptrunc"
            for op in ("copysign", "sqrt_div"):
                for flags in ("", "arcp ", "fast "):
                    for keep in (False, True):
                        name = f"r8_crossfp_{len(cases)}"
                        body = [f"%a = load {ty(src)}, ptr %p, align 1"]
                        if op == "sqrt_div":
                            declarations.add(f"declare {ty(src)} @llvm.sqrt.{suffix(src)}({ty(src)})")
                            body += [f"%sq = call {flags}{ty(src)} @llvm.sqrt.{suffix(src)}({ty(src)} %a)",
                                     f"%cast = {cast} {flags}{ty(src)} %sq to {ty(dst)}",
                                     f"%r = fdiv {flags}{ty(dst)} {const(dst, 8)}, %cast"]
                        else:
                            declarations.add(f"declare {ty(dst)} @llvm.copysign.{suffix(dst)}({ty(dst)}, {ty(dst)})")
                            body += [f"%cast = {cast} {flags}{ty(src)} %a to {ty(dst)}",
                                     f"%r = call {ty(dst)} @llvm.copysign.{suffix(dst)}({ty(dst)} {const(dst, 3)}, {ty(dst)} %cast)"]
                        body.append(f"store {ty(dst)} %r, ptr %out, align 1")
                        if keep:
                            body.append(f"store {ty(dst)} %cast, ptr %extra, align 1")
                        definitions.append(f'define void @{name}(ptr %p, ptr %out, ptr %extra) "reciprocal-estimates"="none" {{\n' + "\n".join(body) + "\nret void\n}")
                        cases.append((name, src, dst, n, op, flags, keep))
    return "\n".join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_fp_sign_and_sqrt_casts(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    buf = ctypes.c_ubyte * 128
    fmt = {"half": "e", "float": "f", "double": "d"}
    for name, src, dst, n, op, flags, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        inputs = (4., 16., 64.) if op == "sqrt_div" else (2., -2., 0., -0.) if not flags else (2., -2.)
        for x in inputs:
            p = buf(*(struct.pack("<" + fmt[src], x)*n))
            out, extra = buf(*([0xcd]*128)), buf(*([0xa5]*128))
            fn(p, out, extra)
            converted = x**0.5 if op == "sqrt_div" else x
            value = 8/converted if op == "sqrt_div" else (-3. if struct.pack("<d", x)[7] & 128 else 3.)
            expected = struct.pack("<" + fmt[dst], value)*n
            assert bytes(out) == expected + bytes([0xcd])*(128-len(expected)), (name, x)
            expected_extra = struct.pack("<" + fmt[dst], converted)*n
            assert bytes(extra) == (expected_extra + bytes([0xa5])*(128-len(expected_extra))
                                    if keep else bytes([0xa5])*128), (name, x)
