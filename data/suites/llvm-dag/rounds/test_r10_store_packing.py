"""Store packed float/integer halves, with and without store splitting."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs, cases = [], []
    for wide in (32, 64, 128):
        half = wide//2
        for low_float, high_float in ((False, False), (True, False), (False, True), (True, True)):
            if half == 64 and (low_float or high_float):
                ft = "double"
            elif half == 32:
                ft = "float"
            elif half == 16:
                ft = "half"
            for low_bits, high_bits in ((half, half), (half//2, half), (half, half//2)):
                if (low_float and low_bits != half) or (high_float and high_bits != half):
                    continue
                for shift in (half-1, half, half+1):
                    for keep in (0, 1, 2, 3):
                        for volatile in (False, True):
                            name = f"r10_pack_{len(cases)}"
                            lt, ht = ft if low_float else f"i{low_bits}", ft if high_float else f"i{high_bits}"
                            body = [f"%lo = load {lt}, ptr %pl, align 1", f"%hi = load {ht}, ptr %ph, align 1"]
                            if low_float:
                                body.append(f"%li = bitcast {lt} %lo to i{half}")
                            if high_float:
                                body.append(f"%hi_i = bitcast {ht} %hi to i{half}")
                            body += [f"%l = zext i{low_bits} {'%li' if low_float else '%lo'} to i{wide}",
                                     f"%h = zext i{high_bits} {'%hi_i' if high_float else '%hi'} to i{wide}",
                                     f"%s = shl i{wide} %h, {shift}", f"%r = or i{wide} %l, %s",
                                     f"store {'volatile ' if volatile else ''}i{wide} %r, ptr %out, align 1"]
                            for bit, v in ((1, "l"), (2, "s")):
                                if keep & bit:
                                    body += [f"%e{v} = getelementptr i8, ptr %out, i64 {32*bit}", f"store i{wide} %{v}, ptr %e{v}, align 1"]
                            defs.append(f"define void @{name}(ptr %pl, ptr %ph, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                            cases.append((name, wide, low_bits, high_bits, shift, keep))
    return "\n".join(defs), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-force-split-store"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_packed_store_splitting_and_use_guards(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    buf = ctypes.c_ubyte*128
    for name, wide, lb, hb, shift, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        for lo, hi in ((0, 0), (0x1234abcd, 0xfedc9876), (0xffffffffffffffff, 0x8000000000000001)):
            lo &= (1 << lb)-1
            hi &= (1 << hb)-1
            shifted = (hi << shift) & ((1 << wide)-1)
            expected = bytearray([0x5a]*128)
            expected[:wide//8] = (lo | shifted).to_bytes(wide//8, "little")
            if keep & 1:
                expected[32:32+wide//8] = lo.to_bytes(wide//8, "little")
            if keep & 2:
                expected[64:64+wide//8] = shifted.to_bytes(wide//8, "little")
            out = buf(*([0x5a]*128))
            fn(buf(*lo.to_bytes(lb//8, "little")), buf(*hi.to_bytes(hb//8, "little")), out)
            assert bytes(out) == expected, (name, lo, hi)
