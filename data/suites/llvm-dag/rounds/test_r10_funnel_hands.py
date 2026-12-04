"""Logical folds across byte swaps and two-input funnel shifts."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs, decls, cases = [], set(), []
    for bits, n in ((16, 1), (32, 1), (64, 1), (32, 4), (64, 2), (16, 8), (32, 8)):
        t = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
        for hand in ("bswap", "fshl", "fshr"):
            intr = f"llvm.{hand}.{suffix}"
            args = t if hand == "bswap" else f"{t}, {t}, {t}"
            decls.add(f"declare {t} @{intr}({args})")
            for logic in ("and", "or", "xor"):
                for keep in (0, 1, 2, 3):
                    name = f"r10_funnel_logic_{len(cases)}"
                    body = [f"%{p} = load {t}, ptr %p{p}, align 1" for p in "abcd"]
                    if hand == "bswap":
                        body += [f"%left = call {t} @{intr}({t} %a)", f"%right = call {t} @{intr}({t} %b)"]
                    else:
                        body.append(f"%s = trunc i128 %shift to i{bits}")
                        sval = "%s"
                        if n > 1:
                            mask = "<" + ", ".join("i32 0" for _ in range(n)) + ">"
                            body += [f"%ss = insertelement {t} poison, i{bits} %s, i32 0",
                                     f"%sv = shufflevector {t} %ss, {t} poison, <{n} x i32> {mask}"]
                            sval = "%sv"
                        body += [f"%left = call {t} @{intr}({t} %a, {t} %c, {t} {sval})",
                                 f"%right = call {t} @{intr}({t} %b, {t} %d, {t} {sval})"]
                    body += [f"%r = {logic} {t} %left, %right", f"store {t} %r, ptr %out, align 1"]
                    if keep & 1:
                        body.append(f"store {t} %left, ptr %extra, align 1")
                    if keep & 2:
                        body += ["%second = getelementptr i8, ptr %extra, i64 64", f"store {t} %right, ptr %second, align 1"]
                    defs.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %pd, ptr %out, ptr %extra, i128 %shift) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, bits, n, hand, logic, keep))
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_logic_of_funnel_shifts_and_byte_swaps(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu,
                          "-combiner-topological-sorting=false")
    buf = ctypes.c_ubyte * 128
    for name, bits, n, hand, logic, keep in cases:
        fn = getattr(lib, name)
        # SysV passes the i128 shift as two consecutive integer argument words.
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 6 + [ctypes.c_uint64] * 2, None
        full = (1 << bits)-1
        values = [[(0x123456789abcdef + j * 0x3737 + k * 0x5555) & full for j in range(n)] for k in range(4)]
        pack = lambda xs: b"".join(x.to_bytes(bits // 8, "little") for x in xs)
        for amount in (0, 7, bits + 3):
            shift = amount % bits
            def apply(x, y):
                if hand == "bswap":
                    return int.from_bytes(x.to_bytes(bits // 8, "little"), "big")
                if hand == "fshl":
                    return x if not shift else ((x << shift) | (y >> (bits-shift))) & full
                return y if not shift else ((x << (bits-shift)) | (y >> shift)) & full
            left = [apply(x, y) for x, y in zip(values[0], values[2])]
            right = [apply(x, y) for x, y in zip(values[1], values[3])]
            expected = pack([a & b if logic == "and" else a | b if logic == "or" else a ^ b for a, b in zip(left, right)])
            extra_expected = bytearray([0x5a] * 128)
            if keep & 1:
                extra_expected[:len(expected)] = pack(left)
            if keep & 2:
                extra_expected[64:64+len(expected)] = pack(right)
            out, extra = buf(*([0xa5] * 128)), buf(*([0x5a] * 128))
            fn(*(buf(*pack(v)) for v in values), out, extra, amount, 0)
            assert bytes(out) == expected + bytes([0xa5]) * (128-len(expected)), (name, amount)
            assert bytes(extra) == extra_expected, (name, amount)
