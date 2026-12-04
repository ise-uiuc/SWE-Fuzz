"""Address-space and illegal-memory-type guards with exact byte oracles."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_select_extloads_across_address_spaces(run_cli, tmp_path, cpu):
    defs, cases = [], []
    for left_bits, right_bits in ((8, 8), (8, 16), (16, 32), (32, 32)):
        for left_ext, right_ext in (("sext", "sext"), ("zext", "zext"), ("sext", "zext")):
            for left_as, right_as in ((0, 0), (0, 1), (1, 0), (1, 1)):
                name = f"r10_as_select_{len(cases)}"
                body = []
                for value, pointer, bits, space, ext in (("a", "p", left_bits, left_as, left_ext),
                                                        ("b", "q", right_bits, right_as, right_ext)):
                    ptrtype = f"ptr addrspace({space})" if space else "ptr"
                    ptrvalue = "%" + pointer
                    body += [f"%{value} = load i{bits}, {ptrtype} {ptrvalue}, align 1",
                             f"%{value}ext = {ext} i{bits} %{value} to i64"]
                body += ["%c = icmp ne i32 %control, 0", "%r = select i1 %c, i64 %aext, i64 %bext",
                         "store i64 %r, ptr %out, align 1"]
                lp = f"ptr addrspace({left_as})" if left_as else "ptr"
                rp = f"ptr addrspace({right_as})" if right_as else "ptr"
                defs.append(f"define void @{name}({lp} %p, {rp} %q, ptr %out, i32 %control) {{\n" + "\n".join(body) + "\nret void\n}")
                cases.append((name, left_bits, right_bits, left_ext, right_ext))
    lib = compile_library(run_cli, tmp_path, "\n".join(defs), "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte * 32
    for name, lb, rb, le, re in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3 + [ctypes.c_uint32], None
        for a, b in ((0, (1 << rb)-1), ((1 << lb)-1, 1), (1 << (lb-1), 1 << (rb-1))):
            for control in (0, 1):
                x, bits, ext = (a, lb, le) if control else (b, rb, re)
                if ext == "sext":
                    x = signed(x, bits)
                expected = (x & ((1 << 64)-1)).to_bytes(8, "little")
                out = buf(*([0xa5] * 32))
                fn(buf(*a.to_bytes(lb // 8, "little")), buf(*b.to_bytes(rb // 8, "little")), out, control)
                assert bytes(out) == expected + bytes([0xa5]) * 24, (name, control)


@pytest.mark.parametrize("features", ["+sse2", "-sse,-sse2,-mmx"])
def test_volatile_load_bitcasts_with_illegal_vector_types(run_cli, tmp_path, features):
    defs, cases = [], []
    for bits in (24, 32, 48, 64, 96, 128):
        for elem in (8, 16, 32):
            if bits % elem:
                continue
            n, it = bits // elem, f"i{bits}"
            vt = f"<{n} x i{elem}>"
            for direction in (False, True):
                src, dst = (vt, it) if direction else (it, vt)
                for volatile in (False, True):
                    name = f"r10_volatile_cast_{len(cases)}"
                    vol = "volatile " if volatile else ""
                    defs.append(f"""define void @{name}(ptr %p, ptr %out) {{
%x = load {vol}{src}, ptr %p, align 1
%cast = bitcast {src} %x to {dst}
store {dst} %cast, ptr %out, align 1
ret void
}}""")
                    cases.append((name, bits // 8))
    lib = compile_library(run_cli, tmp_path, "\n".join(defs), "-O2", "-disable-cgp",
                          "-mcpu=x86-64", "-mattr=" + features)
    buf = ctypes.c_ubyte * 64
    data = bytes((19 + 37 * j) & 255 for j in range(64))
    for name, size in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        out = buf(*([0xa5] * 64))
        fn(buf(*data), out)
        assert bytes(out) == data[:size] + bytes([0xa5]) * (64 - size), name
