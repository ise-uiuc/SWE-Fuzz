"""Load contracts retained or discarded across freeze and changing bitcasts."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    defs, md, cases = [], [], []
    for fp, bits, fmt in (("half", 16, "e"), ("float", 32, "f"), ("double", 64, "d")):
        for n in (1, 2, 4, 8):
            t = fp if n == 1 else f"<{n} x {fp}>"
            it = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
            for forbidden in (3, 516, 759):
                tag = len(md)
                md.append(f"!{tag} = !{{i32 {forbidden}}}")
                for mode in ("bitcast", "freeze", "negate", "select", "multiuse"):
                    name = f"r10_load_{len(cases)}"
                    body = [f"%x = load {t}, ptr %p, align 1, !nofpclass !{tag}"]
                    value = "%x"
                    if mode == "freeze":
                        body.append(f"%f = freeze {t} %x")
                        value = "%f"
                    elif mode == "negate":
                        body.append(f"%f = fneg {t} %x")
                        value = "%f"
                    elif mode == "select":
                        body += [f"%y = load {t}, ptr %q, align 1, !nofpclass !{tag}",
                                 "%cond = icmp ne i32 %control, 0",
                                 f"%f = select i1 %cond, {t} %x, {t} %y"]
                        value = "%f"
                    body += [f"%r = bitcast {t} {value} to {it}", f"store {it} %r, ptr %out, align 1"]
                    if mode == "multiuse":
                        body += ["%extra = getelementptr i8, ptr %out, i64 128", f"store {t} %x, ptr %extra, align 1"]
                    defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, i32 %control) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, fmt, bits, n, mode))
    for bits, n in ((32, 1), (64, 1), (16, 8), (32, 4), (64, 2), (32, 8), (64, 4)):
        t = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        tag = len(md)
        md.append(f"!{tag} = !{{i{bits} 0, i{bits} {(1 << (bits-1))-1}}}")
        for db in (16, 32, 64):
            if n*bits % db:
                continue
            dn = n*bits//db
            dt = f"i{db}" if dn == 1 else f"<{dn} x i{db}>"
            if dt == t:
                continue
            for frozen in (False, True):
                name = f"r10_load_{len(cases)}"
                body = [f"%x = load {t}, ptr %p, align 1, !range !{tag}"]
                if frozen:
                    body.append(f"%f = freeze {t} %x")
                body += [f"%r = bitcast {t} {'%f' if frozen else '%x'} to {dt}", f"store {dt} %r, ptr %out, align 1"]
                defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, i32 %control) {{\n" + "\n".join(body) + "\nret void\n}")
                cases.append((name, None, bits, n, "range"))
    return "\n".join(defs+md), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_load_nofpclass_and_range_bitcasts(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu="+cpu)
    buf = ctypes.c_ubyte*256
    for name, fmt, bits, n, mode in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32], None
        for control in (0, 1):
            if fmt:
                p = struct.pack("<"+fmt*n, *(2.0+j/4 for j in range(n)))
                q = struct.pack("<"+fmt*n, *(7.0-j/4 for j in range(n)))
            else:
                p = b"".join((17+31*j).to_bytes(bits//8, "little") for j in range(n))
                q = p
            data = bytearray(q if mode == "select" and not control else p)
            if mode == "negate":
                for j in range(n):
                    data[(j+1)*bits//8-1] ^= 0x80
            expected = bytearray([0xa5]*256)
            expected[:len(data)] = data
            if mode == "multiuse":
                expected[128:128+len(p)] = p
            out = buf(*([0xa5]*256))
            fn(buf(*p), buf(*q), out, control)
            assert bytes(out) == expected, (name, control)
