"""Logic of mixed shuffles, shared shifts and casts with observable users."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs, cases = [], []
    for bits, n in ((8, 16), (16, 8), (32, 4), (64, 2), (32, 8), (16, 16), (32, 3)):
        vt = f"<{n} x i{bits}>"
        for op in ("and", "or", "xor"):
            for common_left in (False, True):
                for different_mask in (False, True):
                    for keep in (0, 1, 2, 3):
                        name = f"r10_hands_{len(cases)}"
                        order = [(j * 3 + 1) % (2*n) for j in range(n)]
                        other = [(k + 1) % (2*n) for k in order] if different_mask else order
                        mask = lambda xs: "<" + ", ".join(f"i32 {k}" for k in xs) + ">"
                        x0, x1 = ("%c", "%a") if common_left else ("%a", "%c")
                        y0, y1 = ("%c", "%b") if common_left else ("%b", "%c")
                        body = [f"%{v} = load {vt}, ptr %p{v}, align 1" for v in "abc"]
                        body += [f"%x = shufflevector {vt} {x0}, {vt} {x1}, <{n} x i32> {mask(order)}",
                                 f"%y = shufflevector {vt} {y0}, {vt} {y1}, <{n} x i32> {mask(other)}",
                                 f"%r = {op} {vt} %x, %y", f"store {vt} %r, ptr %out, align 1"]
                        for k, v in ((1, "x"), (2, "y")):
                            if keep & k:
                                body += [f"%e{v} = getelementptr i8, ptr %out, i64 {64*k}",
                                         f"store {vt} %{v}, ptr %e{v}, align 1"]
                        defs.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                        cases.append((name, bits, n, op, common_left, order, other, keep))
    return "\n".join(defs), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-mcpu=x86-64"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_common_shuffle_operands_and_live_hands(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    buf = ctypes.c_ubyte * 256
    for name, bits, n, op, left, order, other, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*4, None
        mask = (1 << bits)-1
        for seed in (0, 197):
            a = [(seed + 37*j) & mask for j in range(n)]
            b = [(mask - seed - 19*j) & mask for j in range(n)]
            c = [(seed ^ (mask//3 + 13*j)) & mask for j in range(n)]
            x = [(c+a if left else a+c)[k] for k in order]
            y = [(c+b if left else b+c)[k] for k in other]
            r = [{"and": u & v, "or": u | v, "xor": u ^ v}[op] for u, v in zip(x, y)]
            pack = lambda xs: b"".join(k.to_bytes(bits//8, "little") for k in xs)
            expected = bytearray([0xa5]*256)
            expected[:n*bits//8] = pack(r)
            if keep & 1:
                expected[64:64+n*bits//8] = pack(x)
            if keep & 2:
                expected[128:128+n*bits//8] = pack(y)
            out = buf(*([0xa5]*256))
            fn(buf(*pack(a)), buf(*pack(b)), buf(*pack(c)), out)
            assert bytes(out) == expected, (name, seed)
