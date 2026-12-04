"""Wrapped integer ranges on loads whose bitcasts change memory types."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    defs, metadata, cases = [], [], []
    for bits, fp, fmt in ((32, "float", "f"), (64, "double", "d")):
        for n in (1, 2, 4, 8):
            it = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
            ft = fp if n == 1 else f"<{n} x {fp}>"
            for bounds in ((1, -1), (5, 3)):
                tag = len(metadata)
                metadata.append(f"!{tag} = !{{i{bits} {bounds[0]}, i{bits} {bounds[1]}}}")
                for mode in ("plain", "volatile", "freeze", "arithmetic", "float_select"):
                    name = f"r10_range_cast_{len(cases)}"
                    vol = "volatile " if mode == "volatile" else ""
                    body = [f"%a = load {vol}{it}, ptr %p, align 1, !range !{tag}"]
                    val = "%a"
                    if mode == "freeze":
                        body.append(f"%fr = freeze {it} %a")
                        val = "%fr"
                    body.append(f"%f = bitcast {it} {val} to {ft}")
                    result = "%f"
                    if mode == "arithmetic":
                        one = "1.0" if n == 1 else "<" + ", ".join(f"{fp} 1.0" for _ in range(n)) + ">"
                        body.append(f"%sum = fadd {ft} %f, {one}")
                        result = "%sum"
                    elif mode == "float_select":
                        body += [f"%b = load {it}, ptr %q, align 1, !range !{tag}",
                                 f"%g = bitcast {it} %b to {ft}", "%c = icmp ne i32 %control, 0",
                                 f"%sel = select i1 %c, {ft} %f, {ft} %g"]
                        result = "%sel"
                    body.append(f"store {ft} {result}, ptr %out, align 1")
                    defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, i32 %control) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, fmt, n, mode))
    return "\n".join(defs + metadata), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_wrapped_range_load_casts(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte * 128
    for name, fmt, n, mode in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3 + [ctypes.c_uint32], None
        a, b = [2.0 + j / 4 for j in range(n)], [8.0 - j / 4 for j in range(n)]
        pack = lambda values: struct.pack("<" + fmt * n, *values)
        for control in (0, 1):
            result = b if mode == "float_select" and not control else a
            if mode == "arithmetic":
                result = [x + 1.0 for x in result]
            expected = pack(result)
            out = buf(*([0xa5] * 128))
            fn(buf(*pack(a)), buf(*pack(b)), out, control)
            assert bytes(out) == expected + bytes([0xa5]) * (128 - len(expected)), name


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_wrapped_ranges_with_integer_lane_changes(run_cli, tmp_path, cpu):
    defs, md, cases = [], [], []
    for bits, n in ((64, 1), (32, 4), (64, 2), (16, 8), (32, 8), (64, 4)):
        it = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        tag = len(md)
        md.append(f"!{tag} = !{{i{bits} 5, i{bits} 3}}")
        for dest in (8, 16, 32, 64):
            dn = n * bits // dest
            dt = f"<{dn} x i{dest}>"
            if it == dt:
                continue
            for frozen in (False, True):
                name = f"r10_lane_range_{len(cases)}"
                body = [f"%a = load {it}, ptr %p, align 1, !range !{tag}"]
                if frozen:
                    body.append(f"%fr = freeze {it} %a")
                body += [f"%cast = bitcast {it} {'%fr' if frozen else '%a'} to {dt}",
                         f"store {dt} %cast, ptr %out, align 1"]
                defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                cases.append((name, bits, n))
    lib = compile_library(run_cli, tmp_path, "\n".join(defs + md), "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte * 128
    for name, bits, n in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        data = b"".join((65535 - 17 * j).to_bytes(bits // 8, "little") for j in range(n))
        out = buf(*([0xa5] * 128))
        fn(buf(*data), out)
        assert bytes(out) == data + bytes([0xa5]) * (128 - len(data)), name
