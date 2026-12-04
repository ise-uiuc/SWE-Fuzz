"""FMA constant coefficients, reassociation and inexpensive negation."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    declarations, definitions, cases = set(), [], []
    for t, n in (("float", 1), ("double", 1), ("float", 4), ("double", 2), ("float", 8)):
        vt = t if n == 1 else f"<{n} x {t}>"
        suffix = ("f32" if t == "float" else "f64")
        if n != 1:
            suffix = f"v{n}" + suffix
        declarations.add(f"declare {vt} @llvm.fma.{suffix}({vt}, {vt}, {vt})")
        def const(k):
            return str(float(k)) if n == 1 else "<" + ", ".join(f"{t} {float(k)}" for _ in range(n)) + ">"
        for flags in ("", "nnan ninf ", "nnan ninf nsz ", "reassoc ", "fast "):
            for k in (0, 1, -1, 3):
                for form in ("normal", "mul_input", "mul_addend", "same_addend", "negative_addend", "negative_input", "both_negative", "constant_addend", "zero_addend"):
                    for commute in (False, True):
                        name = f"r6_fma_coeff_{len(cases)}"
                        prefix = f"%a = load {vt}, ptr %pa, align 1\n%b = load {vt}, ptr %pb, align 1"
                        x, y, z = "%a", const(k), "%b"
                        body = ""
                        if form == "mul_input":
                            body = f"%mul = fmul {flags}{vt} %a, {const(3)}\n"
                            x = "%mul"
                        elif form == "mul_addend":
                            body = f"%mul = fmul {flags}{vt} %a, {const(4)}\n"
                            z = "%mul"
                        elif form == "same_addend":
                            z = "%a"
                        elif form == "negative_addend":
                            body = f"%neg = fneg {vt} %a\n"
                            z = "%neg"
                        elif form == "negative_input":
                            body = f"%neg = fneg {vt} %a\n"
                            x = "%neg"
                        elif form == "both_negative":
                            body = f"%nx = fneg {vt} %a\n%ny = fneg {vt} %b\n"
                            x, y, z = "%nx", "%ny", const(k)
                        elif form == "constant_addend":
                            z = const(7)
                        elif form == "zero_addend":
                            z = const(-0.0)
                        if commute:
                            x, y = y, x
                        body += f"%r = call {flags}{vt} @llvm.fma.{suffix}({vt} {x}, {vt} {y}, {vt} {z})\nstore {vt} %r, ptr %out, align 1\nret void"
                        definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{prefix}\n{body}\n}}")
                        def oracle(a, b, form=form, k=k):
                            x = 3*a if form == "mul_input" else -a if form == "negative_input" else a
                            z = 4*a if form == "mul_addend" else a if form == "same_addend" else -a if form == "negative_addend" else 7 if form == "constant_addend" else 0 if form == "zero_addend" else b
                            return a*b+k if form == "both_negative" else x*k+z
                        cases.append((name, t, n, oracle))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-mcpu=haswell"),
                                     ("-O3", "-disable-cgp", "-mcpu=x86-64")])
def test_fma_coefficient_folds(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, t, n, oracle in cases:
        ty = ctypes.c_float if t == "float" else ctypes.c_double
        vec = ty*n
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for a, b in ((2., 4.), (-4., 2.), (0.5, -8.), (-0.5, 16.)):
            # Dyadic inputs and small integer coefficients make all allowed
            # reassociations exact in both single and double precision.
            aa = [a+j/16 for j in range(n)]
            bb = [b-j/16 for j in range(n)]
            out = vec()
            fn(vec(*aa), vec(*bb), out)
            assert list(out) == [oracle(x, y) for x, y in zip(aa, bb)], name
