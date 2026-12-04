"""Observe constant copysign results as integer arithmetic, across FP casts."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    types = (("half",16), ("float",32), ("double",64))
    for src, sb in types:
        for dst, db in types:
            for n in (1, 4):
                st = src if n == 1 else f"<{n} x {src}>"
                dt = dst if n == 1 else f"<{n} x {dst}>"
                it = f"i{db}" if n == 1 else f"<{n} x i{db}>"
                suffix = ("" if n == 1 else f"v{n}") + f"f{db}"
                declarations.add(f"declare {dt} @llvm.copysign.{suffix}({dt}, {dt})")
                magnitude = "3.0" if n == 1 else "<" + ", ".join(f"{dst} 3.0" for _ in range(n)) + ">"
                one = "1" if n == 1 else "<" + ", ".join(f"i{db} 1" for _ in range(n)) + ">"
                for keep in (False, True):
                    name = f"r8_intsign_{len(cases)}"
                    body = [f"%x = load {st}, ptr %p, align 1"]
                    sign = "%x"
                    if sb != db:
                        cast = "fpext" if sb < db else "fptrunc"
                        body.append(f"%c = {cast} {st} %x to {dt}")
                        sign = "%c"
                    body += [f"%fp = call {dt} @llvm.copysign.{suffix}({dt} {magnitude}, {dt} {sign})",
                             f"%bits = bitcast {dt} %fp to {it}",
                             f"%r = add {it} %bits, {one}",
                             f"store {it} %r, ptr %out, align 1"]
                    if keep:
                        body.append(f"store {dt} %fp, ptr %extra, align 1")
                    definitions.append(f"define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, src, dst, db, n, keep))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_integer_uses_of_copied_signs(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=" + cpu, "-combiner-topological-sorting=true")
    buf = ctypes.c_ubyte*64
    fmt = {"half":"e", "float":"f", "double":"d"}
    for name, src, dst, bits, n, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        for x in (0., -0., 2., -2., float("inf"), -float("inf")):
            p = buf(*(struct.pack("<"+fmt[src], x)*n))
            out, extra = buf(*([0xcd]*64)), buf(*([0xa5]*64))
            fn(p, out, extra)
            negative = bool(struct.pack("<d", x)[7]&128)
            raw = struct.pack("<"+fmt[dst], -3. if negative else 3.)
            expected = (int.from_bytes(raw,"little")+1).to_bytes(bits//8,"little")*n
            assert bytes(out) == expected+bytes([0xcd])*(64-len(expected)), (name,x)
            assert bytes(extra) == (raw*n+bytes([0xa5])*(64-len(raw)*n)
                                    if keep else bytes([0xa5])*64), (name,x)
