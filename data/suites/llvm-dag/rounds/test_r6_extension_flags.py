"""Defined no-wrap/nonnegative casts and bit counts with promoted types."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, declarations, cases = [], set(), []
    def add(body, oracle):
        name = f"r6_cast_flags_{len(cases)}"
        definitions.append(f"define i64 @{name}(i64 %arg) {{\n{body}\nret i64 %r\n}}")
        cases.append((name, oracle))

    for bits in (3, 5, 7, 8, 9, 15, 16, 23, 31):
        for wide in (32, 64):
            for diff in (wide-bits, wide-bits-1, wide-1):
                for form in ("extend_not", "mask_xor", "bad_mask"):
                    declarations.add(f"declare i{wide} @llvm.ctlz.i{wide}(i{wide}, i1 immarg)")
                    mask = (1 << bits)-1
                    if form == "extend_not":
                        body = f"%x = trunc i64 %arg to i{bits}\n%not = xor i{bits} %x, -1\n%v = zext i{bits} %not to i{wide}"
                    else:
                        bitmask = mask if form == "mask_xor" else mask ^ 1
                        body = ("%x = add i64 %arg, 0" if wide == 64 else "%x = trunc i64 %arg to i32")
                        body += f"\n%not = xor i{wide} %x, {mask}\n%v = and i{wide} %not, {bitmask}"
                    body += f"\n%count = call i{wide} @llvm.ctlz.i{wide}(i{wide} %v, i1 false)\n%sub = sub i{wide} %count, {diff}"
                    body += "\n%r = zext i32 %sub to i64" if wide == 32 else "\n%r = add i64 %sub, 0"
                    def oracle(a, bits=bits, wide=wide, diff=diff, form=form):
                        mask = (1 << bits)-1
                        value = (a ^ mask) & (mask if form != "bad_mask" else mask ^ 1)
                        return (wide-value.bit_length()-diff) & ((1 << wide)-1)
                    add(body, oracle)
        declarations.add(f"declare i{bits} @llvm.ctpop.i{bits}(i{bits})")
        add(f"%x = trunc i64 %arg to i{bits}\n%pop = call i{bits} @llvm.ctpop.i{bits}(i{bits} %x)\n%r = zext i{bits} %pop to i64",
            lambda a, bits=bits: (a & ((1 << bits)-1)).bit_count())
        declarations.add(f"declare i{bits} @llvm.abs.i{bits}(i{bits}, i1 immarg)")
        for keep_min in (False, True):
            # Set a bit below the sign bit to exclude the minimum signed
            # integer from abs(min_poison), even for unusual source widths.
            body = f"%x = trunc i64 %arg to i{bits}\n"
            if not keep_min:
                body += f"%safe = or i{bits} %x, 1\n"
            body += f"%abs = call i{bits} @llvm.abs.i{bits}(i{bits} {'%x' if keep_min else '%safe'}, i1 {'false' if keep_min else 'true'})\n%r = zext i{bits} %abs to i64"
            add(body, lambda a, bits=bits, keep_min=keep_min: abs(signed(a if keep_min else a | 1, bits)))

    for src in (16, 32, 64):
        for mid in (3, 7, 8):
            for dst in (16, 32, 64):
                if mid >= min(src, dst):
                    continue
                for flags in ("", "nsw ", "nuw ", "nuw nsw "):
                    for ext in ("sext", "zext nneg"):
                        # The argument is masked to a signed-positive mid-bit
                        # value, so every flagged cast here is defined.
                        body = f"%limited = and i64 %arg, {(1 << (mid-1))-1}\n"
                        body += f"%x = trunc i64 %limited to i{src}\n" if src < 64 else "%x = add i64 %limited, 0\n"
                        body += f"%tr = trunc {flags}i{src} %x to i{mid}\n%ext = {ext} i{mid} %tr to i{dst}"
                        body += f"\n%r = zext i{dst} %ext to i64" if dst < 64 else "\n%r = add i64 %ext, 0"
                        add(body, lambda a, mid=mid: a & ((1 << (mid-1))-1))
    # SIGN_EXTEND of arithmetic on a narrow zero extension, with both one
    # use and a live intermediate preserved in the return value.
    for narrow in (3, 7, 8, 16):
        for intermediate in (32,):
            for op in ("neg", "decrement"):
                body = f"%x = trunc i64 %arg to i{narrow}\n%z = zext i{narrow} %x to i{intermediate}\n"
                body += f"%v = sub i{intermediate} 0, %z" if op == "neg" else f"%v = add i{intermediate} %z, -1"
                body += f"\n%r = sext i{intermediate} %v to i64"
                add(body, lambda a, narrow=narrow, op=op: -(a & ((1 << narrow)-1)) if op == "neg" else (a & ((1 << narrow)-1))-1)
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-mcpu=haswell"),
                                     ("-O3", "-disable-cgp", "-mcpu=x86-64", "-combiner-topological-sorting=false")])
def test_promoted_bitcounts_and_flagged_casts(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint64]
        fn.restype = ctypes.c_uint64
        for a in (0, 1, 7, 127, 128, 65535, 0xaaaaaaaaaaaaaaaa, 0xffffffffffffffff):
            assert fn(a) == oracle(a) & ((1 << 64)-1), (name, a)
