"""Signed call-result ranges crossing ABI assertions and three-way compares."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def range_module():
    defs, md, cases = [], [], []
    for bits in (8, 16, 32):
        for attr in ("signext", "zeroext"):
            callee = f"r10_range_source_{bits}_{attr}"
            defs.append(f"define {attr} i{bits} @{callee}(i64 %arg) noinline {{\n%r = trunc i64 %arg to i{bits}\nret i{bits} %r\n}}")
            for rb in (1, 3, bits-1):
                for shape in ("signed", "negative", "positive"):
                    lo, hi = {"signed": (-(1 << rb), 1 << rb),
                              "negative": (-(1 << rb), 0),
                              "positive": (0, 1 << rb)}[shape]
                    if hi-lo == 1 << bits:
                        hi -= 1
                    tag = len(md)
                    md.append(f"!{tag} = !{{i{bits} {lo}, i{bits} {hi}}}")
                    for ext in ("sext", "zext"):
                        for keep in (False, True):
                            name = f"r10_range_{len(cases)}"
                            body = [f"%v = call {attr} i{bits} @{callee}(i64 %arg), !range !{tag}",
                                    f"%r = {ext} i{bits} %v to i64"]
                            if keep:
                                body.append(f"store i{bits} %v, ptr %out, align 1")
                            defs.append(f"define i64 @{name}(i64 %arg, ptr %out) {{\n" + "\n".join(body) + "\nret i64 %r\n}")
                            cases.append((name, bits, ext, keep, lo, hi))
    return "\n".join(defs + md), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_signed_and_wrapping_call_ranges(run_cli, tmp_path, options):
    ir, cases = range_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, ext, keep, lo, hi in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_uint64, ctypes.c_void_p], ctypes.c_uint64
        for x in sorted({lo, hi-1, (lo+hi)//2}):
            out = ctypes.c_uint64(0x123456789abcdef0)
            value = x if ext == "sext" else x & ((1 << bits)-1)
            assert fn(x & ((1 << 64)-1), ctypes.byref(out)) == value & ((1 << 64)-1), (name, x)
            expected = ((0x123456789abcdef0 & ~((1 << bits)-1)) | (x & ((1 << bits)-1))) if keep else 0x123456789abcdef0
            assert out.value == expected, (name, x)


def compare_module():
    defs, decls, cases = [], set(), []
    for src in (8, 16, 32, 64):
        for dst in (8, 16, 32, 64):
            for n in (1, 4, 8):
                ty = lambda b: f"i{b}" if n == 1 else f"<{n} x i{b}>"
                suffix = lambda b: f"i{b}" if n == 1 else f"v{n}i{b}"
                st, dt = ty(src), ty(dst)
                for kind in ("scmp", "ucmp"):
                    intrinsic = f"llvm.{kind}.{suffix(dst)}.{suffix(src)}"
                    decls.add(f"declare {dt} @{intrinsic}({st}, {st})")
                    for mode in ("variable", "same", "zero", "max", "min"):
                        name = f"r10_cmp_{len(cases)}"
                        constant = {"zero": 0, "max": (1 << (src-1))-1, "min": 1 << (src-1)}.get(mode, 0)
                        c = str(constant) if n == 1 else "<" + ", ".join(f"i{src} {constant}" for _ in range(n)) + ">"
                        rhs = "%b" if mode == "variable" else "%a" if mode == "same" else c
                        body = [f"%a = load {st}, ptr %pa, align 1", f"%b = load {st}, ptr %pb, align 1",
                                f"%r = call {dt} @{intrinsic}({st} %a, {st} {rhs})", f"store {dt} %r, ptr %out, align 1"]
                        defs.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                        cases.append((name, src, dst, n, kind, mode, constant))
    return "\n".join(sorted(decls)+defs), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_three_way_compare_widths_and_constants(run_cli, tmp_path, cpu):
    ir, cases = compare_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    for name, src, dst, n, kind, mode, constant in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        mask = (1 << src)-1
        for seed in (0, 1 << (src-1), mask):
            a = [(seed + 31*j) & mask for j in range(n)]
            b = [(mask - seed - 17*j) & mask for j in range(n)]
            rhs = b if mode == "variable" else a if mode == "same" else [constant]*n
            aa = [signed(x, src) for x in a] if kind == "scmp" else a
            bb = [signed(x, src) for x in rhs] if kind == "scmp" else rhs
            expected = [(x > y)-(x < y) for x, y in zip(aa, bb)]
            pack = lambda xs, bits: b"".join((x & ((1 << bits)-1)).to_bytes(bits//8, "little") for x in xs)
            out = buf(*([0xa5]*128))
            fn(buf(*pack(a, src)), buf(*pack(b, src)), out)
            data = pack(expected, dst)
            assert bytes(out) == data + bytes([0xa5])*(128-len(data)), (name, seed)
