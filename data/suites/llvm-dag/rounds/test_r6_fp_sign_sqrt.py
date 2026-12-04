"""x87 legal FABS/FNEG paths and the redundant negative-square-root guard."""
import ctypes
import math
import struct

import pytest

from test_r1_floating import fcompare
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for t, n in (("float", 1), ("double", 1), ("x86_fp80", 1), ("float", 4), ("double", 2)):
        vt = t if n == 1 else f"<{n} x {t}>"
        bt = "i1" if n == 1 else f"<{n} x i1>"
        ot = "double" if t == "x86_fp80" else vt
        suffix = {"float": "f32", "double": "f64", "x86_fp80": "f80"}[t]
        if n != 1:
            suffix = f"v{n}" + suffix
        def const(k):
            if t == "x86_fp80":
                return {0: "0xK00000000000000000000", 1: "0xK3FFF8000000000000000", -1: "0xKBFFF8000000000000000", 3: "0xK4000C000000000000000", 4: "0xK40018000000000000000"}[k]
            return f"{float(k)}" if n == 1 else "<" + ", ".join(f"{t} {float(k)}" for _ in range(n)) + ">"
        for flags in ("", "nnan ", "nsz ", "nnan nsz "):
            for pred in ("olt", "ole", "ogt", "oge", "ult", "ule", "ugt", "uge", "oeq", "une"):
                for x, y in ((-1, 1), (1, -1), (3, 4), (-1, -1)):
                    for commute in (False, True):
                        name = f"r6_fp_sign_{len(cases)}"
                        prefix = f"%input = load {ot}, ptr %pa, align 1\n%a = fpext double %input to {vt}" if t == "x86_fp80" else f"%a = load {vt}, ptr %pa, align 1"
                        left, right = ("%factor", "%a") if commute else ("%a", "%factor")
                        body = f"%cmp = fcmp {pred} {vt} %a, {const(0)}\n%factor = select {bt} %cmp, {vt} {const(x)}, {vt} {const(y)}\n%mul = fmul {flags}{vt} {left}, {right}"
                        ending = "%r = fptrunc x86_fp80 %mul to double" if t == "x86_fp80" else f"%r = fadd {vt} %mul, {const(0)}"
                        definitions.append(f"define void @{name}(ptr %pa, ptr %out) {{\n{prefix}\n{body}\n{ending}\nstore {ot} %r, ptr %out, align 1\nret void\n}}")
                        cases.append((name, "double" if t == "x86_fp80" else t, n, flags, lambda a, pred=pred, x=x, y=y: a*(x if fcompare(a, 0., pred) else y), False))
        declarations.add(f"declare {vt} @llvm.sqrt.{suffix}({vt})")
        nan = "0xK7FFFC000000000000000" if t == "x86_fp80" else "0x7FF8000000000000" if n == 1 else "<" + ", ".join(f"{t} 0x7FF8000000000000" for _ in range(n)) + ">"
        for pred in ("olt", "ult", "ole", "oeq"):
            name = f"r6_fp_sign_{len(cases)}"
            prefix = f"%input = load double, ptr %pa, align 1\n%a = fpext double %input to {vt}" if t == "x86_fp80" else f"%a = load {vt}, ptr %pa, align 1"
            body = f"%s = call {vt} @llvm.sqrt.{suffix}({vt} %a)\n%cmp = fcmp {pred} {vt} %a, {const(0)}\n%sel = select {bt} %cmp, {vt} {nan}, {vt} %s"
            ending = "%r = fptrunc x86_fp80 %sel to double" if t == "x86_fp80" else f"%r = fadd {vt} %sel, {const(0)}"
            definitions.append(f"define void @{name}(ptr %pa, ptr %out) {{\n{prefix}\n{body}\n{ending}\nstore {ot} %r, ptr %out, align 1\nret void\n}}")
            cases.append((name, "double" if t == "x86_fp80" else t, n, "", lambda a, pred=pred: math.nan if fcompare(a, 0., pred) or a < 0 else math.sqrt(a), True))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_sign_factor_and_sqrt_guard(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, t, n, flags, oracle, sqrt in cases:
        ty = ctypes.c_float if t == "float" else ctypes.c_double
        vec = ty*n
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        values = [1., 4., 16., -1., -4., -16.]
        if not flags and not sqrt:
            values += [math.inf, -math.inf]
        if sqrt:
            values += [0., math.inf]
        for a in values:
            out = vec()
            fn(vec(*([a]*n)), out)
            expected = oracle(a)
            if math.isnan(expected):
                assert all(math.isnan(x) for x in out), (name, a)
            else:
                fmt = "<f" if t == "float" else "<d"
                assert bytes(out) == struct.pack(fmt, expected)*n, (name, a)
