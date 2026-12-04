"""Cast flags on unknown runtime values, without IR masks folding them away."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for src in (16, 32, 64):
        for mid in (7, 8, 16):
            if mid >= src:
                continue
            for dst in (16, 32, 64):
                if dst <= mid:
                    continue
                for n in (1, 4, 8):
                    def ty(bits):
                        return f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
                    for flags in ("", "nsw ", "nuw ", "nuw nsw "):
                        for keep in (False, True):
                            name = f"r8_cast_{len(cases)}"
                            body = [f"%x = load {ty(src)}, ptr %p, align 1",
                                    f"%t = trunc {flags}{ty(src)} %x to {ty(mid)}",
                                    f"%z = zext nneg {ty(mid)} %t to {ty(dst)}",
                                    f"store {ty(dst)} %z, ptr %out, align 1"]
                            if keep:
                                body += [f"%s = sext {ty(mid)} %t to {ty(dst)}",
                                         f"store {ty(dst)} %s, ptr %extra, align 1"]
                            definitions.append(f"define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n" + "\n".join(body) + "\nret void\n}")
                            cases.append((name, src, mid, dst, n, flags, keep))
    # CSE two extensions of an unknown non-negative value. There is no
    # truncate or mask here for an earlier demanded-bits fold to consume.
    for src, dst in ((8, 32), (16, 64), (32, 64)):
        for n in (1, 4, 8):
            st = f"i{src}" if n == 1 else f"<{n} x i{src}>"
            dt = f"i{dst}" if n == 1 else f"<{n} x i{dst}>"
            name = f"r8_cast_{len(cases)}"
            definitions.append(f"define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n%x = load {st}, ptr %p, align 1\n%s = sext {st} %x to {dt}\n%z = zext nneg {st} %x to {dt}\nstore {dt} %s, ptr %extra, align 1\nstore {dt} %z, ptr %out, align 1\nret void\n}}")
            cases.append((name, src, src, dst, n, "nuw nsw ", True))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell",
                                      "-combiner-topological-sorting=false")])
def test_flagged_unknown_cast_operands(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    buf = ctypes.c_ubyte * 128
    for name, src, mid, dst, n, flags, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (0, 1, 37, (1 << (mid-1))-1):
            values = [(seed+j*11) & ((1 << (mid-1))-1) for j in range(n)]
            # Unflagged truncation may discard high bits; flagged truncations
            # use values within the signed mid-bit range required by nneg.
            inputs = [x + (1 << mid) if not flags else x for x in values]
            p = buf(*b"".join(x.to_bytes(src//8, "little") for x in inputs))
            out, extra = buf(*([0xa5]*128)), buf(*([0x5a]*128))
            fn(p, out, extra)
            expected = b"".join(x.to_bytes(dst//8, "little") for x in values)
            assert bytes(out) == expected + bytes([0xa5])*(128-len(expected)), name
            assert bytes(extra) == (expected + bytes([0x5a])*(128-len(expected))
                                    if keep else bytes([0x5a])*128), name
