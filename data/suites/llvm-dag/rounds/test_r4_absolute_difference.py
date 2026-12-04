"""Absolute differences through mismatched extensions and narrowing."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def absolute_module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32):
        for rhsbits in sorted(set((bits, min(bits*2, 32)))):
            wide = max(bits, rhsbits)*2
            for n in (1, 2, 4, 8, 16):
                def vt(b):
                    return f"i{b}" if n == 1 else f"<{n} x i{b}>"
                t, rt, wt = vt(bits), vt(rhsbits), vt(wide)
                suffix = f"i{wide}" if n == 1 else f"v{n}i{wide}"
                declarations.add(f"declare {wt} @llvm.abs.{suffix}({wt}, i1 immarg)")
                for ext in ("sext", "zext"):
                    for shape in ("plain", "multiuse", "constant", "inreg", "masked", "zero"):
                        for output_bits in (bits, wide):
                            name = f"r4_abs_{len(cases)}"
                            lines = [f"%a = load {t}, ptr %p, align 1", f"%b = load {rt}, ptr %q, align 1", f"%x = {ext} {t} %a to {wt}", f"%y = {ext} {rt} %b to {wt}"]
                            a, b = "%x", "%y"
                            if shape == "constant":
                                b = "7" if n == 1 else "<"+", ".join(f"i{wide} 7" for _ in range(n))+">"
                            elif shape == "zero":
                                b = "0" if n == 1 else "zeroinitializer"
                            elif shape == "inreg":
                                # Retain wide sources while producing sign-extend-inreg.
                                lines = [f"%a = load {wt}, ptr %p, align 1", f"%b = load {wt}, ptr %q, align 1", f"%ta = trunc {wt} %a to {t}", f"%tb = trunc {wt} %b to {rt}", f"%x = sext {t} %ta to {wt}", f"%y = sext {rt} %tb to {wt}"]
                            elif shape == "masked":
                                k = (1<<(bits-1))-1
                                imm = str(k) if n == 1 else "<"+", ".join(f"i{wide} {k}" for _ in range(n))+">"
                                lines += [f"%mx = and {wt} %x, {imm}", f"%my = and {wt} %y, {imm}"]
                                a, b = "%mx", "%my"
                            lines += [f"%diff = sub nsw {wt} {a}, {b}", f"%abs = call {wt} @llvm.abs.{suffix}({wt} %diff, i1 false)"]
                            outt = vt(output_bits)
                            value = "%abs"
                            if output_bits != wide:
                                lines += [f"%r = trunc {wt} %abs to {outt}"]
                                value = "%r"
                            lines += [f"store {outt} {value}, ptr %out, align 1"]
                            if shape == "multiuse":
                                lines += ["%ex = getelementptr i8, ptr %out, i64 128", f"store {wt} %x, ptr %ex, align 1", "%ey = getelementptr i8, ptr %out, i64 256", f"store {wt} %y, ptr %ey, align 1"]
                            definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n"+"\n".join(lines)+"\nret void\n}")
                            cases.append((name, bits, rhsbits, wide, n, ext, shape, output_bits))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_absolute_difference_extensions_and_truncation(run_cli, tmp_path, options):
    ir, cases = absolute_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte*512
    for name, bits, rhsbits, wide, n, ext, shape, output_bits in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for seed in (0, 193):
            p = bytes((j*19+seed)&255 for j in range(512))
            q = bytes((j*37+3+seed)&255 for j in range(512))
            stridea = wide//8 if shape == "inreg" else bits//8
            strideb = wide//8 if shape == "inreg" else rhsbits//8
            aa = [int.from_bytes(p[j*stridea:j*stridea+bits//8], "little") for j in range(n)]
            bb = [int.from_bytes(q[j*strideb:j*strideb+rhsbits//8], "little") for j in range(n)]
            if ext == "sext" or shape == "inreg":
                aa, bb = [signed(x, bits) for x in aa], [signed(y, rhsbits) for y in bb]
            if shape == "constant":
                bb = [7]*n
            elif shape == "zero":
                bb = [0]*n
            elif shape == "masked":
                aa, bb = [x&((1<<(bits-1))-1) for x in aa], [x&((1<<(bits-1))-1) for x in bb]
            def pack(xs, width):
                return b"".join((x&((1<<width)-1)).to_bytes(width//8, "little") for x in xs)
            expected = bytearray([0xcc]*512)
            result = pack([abs(x-y) for x, y in zip(aa, bb)], output_bits)
            expected[:len(result)] = result
            if shape == "multiuse":
                left, right = pack(aa, wide), pack(bb, wide)
                expected[128:128+len(left)] = left
                expected[256:256+len(right)] = right
            pp, qq, out = array(*p), array(*q), array(*([0xcc]*512))
            fn(pp, qq, out)
            assert bytes(out) == expected, (name, seed)
