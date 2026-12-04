"""Load-select guards and store forwarding across scalar/vector memory types."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed
from test_r2_memory_chains import aligned_bytes


def load_module():
    definitions, cases = [], []

    def add(body, oracle):
        name = f"r4_load_{len(cases)}"
        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %mem, ptr %out, i32 %condition) {{\n{body}\nret void\n}}")
        cases.append((name, oracle))

    types = [("i8", 1), ("i16", 2), ("i32", 4), ("i64", 8), ("i128", 16),
             ("<1 x i64>", 8), ("<2 x i64>", 16), ("<4 x i32>", 16),
             ("<16 x i8>", 16), ("<8 x i16>", 16), ("<4 x float>", 16),
             ("<2 x double>", 16), ("<8 x i32>", 32), ("<4 x i64>", 32)]
    for st, ss in types:
        for lt, ls in types:
            if ls > ss:
                continue
            for offset in sorted(set((0, ss-ls))):
                body = f"%v = load {st}, ptr %p, align 1\nstore {st} %v, ptr %mem, align 1\n%address = getelementptr i8, ptr %mem, i64 {offset}\n%r = load {lt}, ptr %address, align 1\nstore {lt} %r, ptr %out, align 1"
                def forward(p, q, mem, out, cond, ss=ss, ls=ls, offset=offset):
                    mem[:ss] = p[:ss]
                    out[:ls] = p[offset:offset+ls]
                add(body, forward)
    # Truncating store followed by a promoted extending load: sign extension
    # cannot be replaced by the unsigned masking used by the zext case.
    for sb in (16, 32, 64):
        for mb in (8, 16, 32):
            if mb >= sb:
                continue
            for ext in ("sext", "zext"):
                for lb in (32, 64):
                    if lb <= mb:
                        continue
                    body = f"%v = load i{sb}, ptr %p, align 1\n%tr = trunc i{sb} %v to i{mb}\nstore i{mb} %tr, ptr %mem, align 1\n%l = load i{mb}, ptr %mem, align 1\n%r = {ext} i{mb} %l to i{lb}\nstore i{lb} %r, ptr %out, align 1"
                    def trunc_forward(p, q, mem, out, cond, mb=mb, lb=lb, ext=ext):
                        mem[:mb//8] = p[:mb//8]
                        x = int.from_bytes(p[:mb//8], "little")
                        if ext == "sext":
                            x = signed(x, mb)
                        out[:lb//8] = (x&((1<<lb)-1)).to_bytes(lb//8, "little")
                    add(body, trunc_forward)

    for bits in (8, 16, 32, 64):
        for mode in ("plain", "volatile", "atomic", "invariant", "dependent", "mixedext", "mixedwidth"):
            for align in (1, bits//8):
                prefix = "%cond = icmp ne i32 %condition, 0\n"
                if mode == "atomic":
                    loads = f"%a = load atomic i{bits}, ptr %p unordered, align {bits//8}\n%b = load atomic i{bits}, ptr %q unordered, align {bits//8}\n"
                elif mode == "mixedwidth" and bits > 8:
                    loads = f"%av = load i{bits}, ptr %p, align {align}\n%bv = load i8, ptr %q, align 1\n%a = zext i{bits} %av to i128\n%b = zext i8 %bv to i128\n"
                else:
                    vol = "volatile " if mode == "volatile" else ""
                    md = ", !invariant.load !0" if mode == "invariant" else ""
                    loads = f"%av = load {vol}i{bits}, ptr %p, align {align}{md}\n%bv = load {vol}i{bits}, ptr %q, align {align}\n"
                    exta = "sext" if mode == "mixedext" else "zext"
                    loads += f"%a = {exta} i{bits} %av to i128\n%b = zext i{bits} %bv to i128\n"
                if mode == "atomic":
                    rt = f"i{bits}"
                else:
                    rt = "i128"
                if mode == "dependent":
                    loads += f"%fromload = icmp eq i{bits} %av, 0\n"
                    condition = "%fromload"
                else:
                    condition = "%cond"
                body = prefix+loads+f"%r = select i1 {condition}, {rt} %a, {rt} %b\nstore {rt} %r, ptr %out, align 1"
                def select_load(p, q, mem, out, cond, bits=bits, mode=mode):
                    a = int.from_bytes(p[:bits//8], "little")
                    b = int.from_bytes(q[:1 if mode == "mixedwidth" and bits>8 else bits//8], "little")
                    if mode == "mixedext":
                        a = signed(a, bits)
                    choose = a == 0 if mode == "dependent" else bool(cond)
                    x = a if choose else b
                    size = bits//8 if mode == "atomic" else 16
                    out[:size] = (x&((1<<(size*8))-1)).to_bytes(size, "little")
                add(body, select_load)
    return "!0 = !{}\n"+"\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-global-alias-analysis=false")])
def test_load_selects_and_typed_forwarding(run_cli, tmp_path, options):
    ir, cases = load_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4+[ctypes.c_uint32]
        fn.restype = None
        for seed, cond in ((0, 0), (193, 1), (255, 0)):
            p = bytearray((seed+j*19)&255 for j in range(128))
            q = bytearray((17+j*31)&255 for j in range(128))
            mem, out = bytearray([0xa5]*128), bytearray([0xcc]*128)
            backing = [aligned_bytes(x) for x in (p, q, mem, out)]
            oracle(p, q, mem, out, cond)
            fn(*(x[1] for x in backing), cond)
            assert [bytes(x[1]) for x in backing] == [p, q, mem, out], (name, seed, cond)
