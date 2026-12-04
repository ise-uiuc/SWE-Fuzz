"""Shift signed no-wrap sums whose sign cannot be inferred from IR masks."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, declarations, cases = [], set(), []
    for small, wide, n in ((8,16,1), (16,32,1), (32,64,1),
                           (8,16,8), (16,32,4), (32,64,2),
                           (16,32,8), (32,64,4)):
        st = f"i{small}" if n == 1 else f"<{n} x i{small}>"
        wt = f"i{wide}" if n == 1 else f"<{n} x i{wide}>"
        def c(bits, x):
            return str(x) if n == 1 else "<" + ", ".join(f"i{bits} {x}" for _ in range(n)) + ">"
        for k in (-7, 7):
            for shift in (1, 3, wide-1):
                for keep in (False, True):
                    name = f"r8_signedshift_{len(cases)}"
                    body = [f"%x = load {st}, ptr %p, align 1",
                            f"%sum = add nsw {st} %x, {c(small,k)}",
                            f"%e = sext {st} %sum to {wt}",
                            f"%r = shl {wt} %e, {c(wide,shift)}",
                            f"store {wt} %r, ptr %out, align 1"]
                    if keep:
                        body.append(f"store {st} %sum, ptr %extra, align 1")
                    definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, small, wide, n, "sum", k, shift, keep))
        for poison in (True, False):
            suffix = ("" if n == 1 else f"v{n}") + f"i{wide}"
            declarations.add(f"declare {wt} @llvm.cttz.{suffix}({wt}, i1 immarg)")
            name = f"r8_signedshift_{len(cases)}"
            body = f"%x = load {st}, ptr %p, align 1\n%e = sext {st} %x to {wt}\n%y = load {wt}, ptr %q, align 1\n%count = call {wt} @llvm.cttz.{suffix}({wt} %y, i1 {str(poison).lower()})\n%r = shl {wt} %e, %count\nstore {wt} %r, ptr %out, align 1\nret void"
            definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n{body}\n}}")
            cases.append((name, small, wide, n, "cttz", 0, 0, False))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_signed_sum_and_bit_count_shifts(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte*128
    for name, small, wide, n, form, k, shift, keep in cases:
        fn = getattr(lib,name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*4, None
        for seed in (-31, 0, 31):
            a = [seed+j for j in range(n)]
            b = [((3 << ((j*3) % (wide-1)))) & ((1 << wide)-1) for j in range(n)]
            def pack(xs, bits):
                return b"".join((x & ((1 << bits)-1)).to_bytes(bits//8,"little") for x in xs)
            p,q = buf(*pack(a,small)),buf(*pack(b,wide))
            out,extra = buf(*([0xcd]*128)),buf(*([0xa5]*128))
            fn(p,q,out,extra)
            result = [(signed(x,small)+k) << shift if form == "sum" else signed(x,small) << ((y & -y).bit_length()-1) for x,y in zip(a,b)]
            expected = pack(result,wide)
            assert bytes(out) == expected+bytes([0xcd])*(128-len(expected)), (name,seed)
            expected_extra = pack([x+k for x in a],small)
            assert bytes(extra) == (expected_extra+bytes([0xa5])*(128-len(expected_extra))
                                    if keep else bytes([0xa5])*128), (name,seed)
