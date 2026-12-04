"""Two overflow operations sharing a sum, joined by boolean carry logic."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32, 64, 128, 256):
        t = f"i{bits}"
        pair = f"{{{t}, i1}}"
        for op in ("uadd", "usub"):
            declarations.add(f"declare {pair} @llvm.{op}.with.overflow.i{bits}({t}, {t})")
        for first, second in (("uadd", "uadd"), ("usub", "usub"), ("uadd", "usub")):
            for mode in ("chain", "reversed", "unconnected", "full_width", "one"):
                for logic in ("or", "xor", "and"):
                    for swap in (False, True):
                        name = f"r6_diamond_{len(cases)}"
                        body = f"%a = load {t}, ptr %pa, align 1\n%b = load {t}, ptr %pb, align 1\n%c = load {t}, ptr %pc, align 1\n"
                        body += f"%r0 = call {pair} @llvm.{first}.with.overflow.i{bits}({t} %a, {t} %b)\n%s0 = extractvalue {pair} %r0, 0\n%f0 = extractvalue {pair} %r0, 1\n"
                        if mode == "full_width":
                            body += f"%bit = add {t} %c, 0\n"
                        elif mode == "one":
                            body += f"%bit = add {t} 0, 1\n"
                        else:
                            body += f"%bit = and {t} %c, 1\n"
                        x, y = ("%bit", "%s0") if mode == "reversed" else ("%a" if mode == "unconnected" else "%s0", "%bit")
                        body += f"%r1 = call {pair} @llvm.{second}.with.overflow.i{bits}({t} {x}, {t} {y})\n%s1 = extractvalue {pair} %r1, 0\n%f1 = extractvalue {pair} %r1, 1\n"
                        l, r = ("%f1", "%f0") if swap else ("%f0", "%f1")
                        body += f"%both = {logic} i1 {l}, {r}\n%flag = zext i1 %both to i8\nstore {t} %s1, ptr %out, align 1\n%fp = getelementptr i8, ptr %out, i64 64\nstore i8 %flag, ptr %fp, align 1\nret void"
                        definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{body}\n}}")
                        cases.append((name, bits, first, second, mode, logic))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_joined_carry_and_borrow_flags(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*128
    for name, bits, first, second, mode, logic in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4
        fn.restype = None
        mask = (1 << bits)-1
        def operation(a, b, op):
            value = a+b if op == "uadd" else a-b
            return value & mask, value < 0 or value > mask
        for a, b, c in ((0, 0, 0), (mask, 0, 1), (mask, 1, 1), (mask, mask, mask),
                        (0, mask, 1), (7, 7, 1), (mask//3, mask//5, mask//7)):
            s0, f0 = operation(a, b, first)
            bit = c if mode == "full_width" else 1 if mode == "one" else c & 1
            x, y = (bit, s0) if mode == "reversed" else (a if mode == "unconnected" else s0, bit)
            s1, f1 = operation(x, y, second)
            flag = f0 or f1 if logic == "or" else f0 != f1 if logic == "xor" else f0 and f1
            expected = bytearray([0xcc]*128)
            expected[:bits//8] = s1.to_bytes(bits//8, "little")
            expected[64] = int(flag)
            inputs = [raw(*v.to_bytes(bits//8, "little")) for v in (a, b, c)]
            out = raw(*([0xcc]*128))
            fn(*inputs, out)
            assert bytes(out) == expected, (name, a, b, c)
