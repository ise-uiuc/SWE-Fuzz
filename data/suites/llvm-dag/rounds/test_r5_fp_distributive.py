"""Contractable distributive multiplies, with exact dyadic input values."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for t, n in (("float",1), ("double",1), ("float",2), ("float",4),
                 ("double",2), ("float",8), ("double",4)):
        vt = t if n == 1 else f"<{n} x {t}>"
        def const(k):
            return str(float(k)) if n == 1 else "<"+", ".join(f"{t} {float(k)}" for _ in range(n))+">"
        for flags in ("contract ", "ninf ", "ninf contract ", "reassoc ninf contract ", "fast "):
            for op in ("fadd", "fsub"):
                for k in (1, -1, 3):
                    for reversed_sub in (False, True):
                        for commute in (False, True):
                            for live in (False, True):
                                name = f"r5_distribute_{len(cases)}"
                                x,y = (const(k), "%a") if reversed_sub else ("%a", const(k))
                                m,nop = ("%b", "%x") if commute else ("%x", "%b")
                                body = f"%a = load {vt}, ptr %pa, align 1\n%b = load {vt}, ptr %pb, align 1\n%x = {op} {flags}{vt} {x}, {y}\n%r = fmul {flags}{vt} {m}, {nop}\nstore {vt} %r, ptr %out, align 1"
                                if live:
                                    body += f"\n%more = getelementptr i8, ptr %out, i64 128\nstore {vt} %x, ptr %more, align 1"
                                definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{body}\nret void\n}}")
                                def inner(a,op=op,k=k,rev=reversed_sub):
                                    x,y = (k,a) if rev else (a,k)
                                    return x+y if op == "fadd" else x-y
                                cases.append((name,t,n,inner,live))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-mcpu=haswell"),
                                     ("-O3", "-disable-cgp", "-mcpu=x86-64")])
def test_distributive_fma_and_one_use_guards(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte*256
    for name,t,n,inner,live in cases:
        ty = ctypes.c_float if t == "float" else ctypes.c_double
        vec = ty*n
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        # Every sum and product here is exactly representable at both
        # precisions, including after permitted reassociation/contraction.
        for a,b in ((2.,4.),(-4.,2.),(0.5,-8.),(-0.5,16.)):
            aa = [a+j/16 for j in range(n)]
            bb = [b-j/16 for j in range(n)]
            out = array(*([0xcc]*256))
            expected = bytearray([0xcc]*256)
            main = bytes(vec(*(inner(x)*y for x,y in zip(aa,bb))))
            expected[:len(main)] = main
            if live:
                other = bytes(vec(*(inner(x) for x in aa)))
                expected[128:128+len(other)] = other
            fn(vec(*aa),vec(*bb),out)
            assert bytes(out) == expected, (name,a,b)
