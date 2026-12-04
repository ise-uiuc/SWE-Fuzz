"""Keep reductions in SelectionDAG and combine matching min/max operations."""
import ctypes
import functools
import operator

import pytest

from test_r1_scalar import compile_library, signed


def reduction_chains_module():
    declarations, definitions, cases = set(), [], []
    for t in ("i8", "i16", "i32", "i64", "float", "double"):
        fp = t in ("float", "double")
        bits = 32 if t == "float" else 64 if t == "double" else int(t[1:])
        suffix = "f32" if t == "float" else "f64" if t == "double" else t
        ops = ("fadd", "fmul", "fmin", "fmax", "fminimum", "fmaximum", "fminimumnum", "fmaximumnum") if fp else ("smin", "smax", "umin", "umax", "add", "mul", "and", "or", "xor")
        for n in (1, 3, 4, 8):
            vt = f"<{n} x {t}>"
            for op in ops:
                reduction = f"llvm.vector.reduce.{op}.v{n}{suffix}"
                start = f"{t} {'-0.0' if op == 'fadd' else '1.0'}, " if op in ("fadd", "fmul") else ""
                declarations.add(f"declare {t} @{reduction}({t}, {vt})" if start else f"declare {t} @{reduction}({vt})")
                scalar_op = {"fmin":"minnum", "fmax":"maxnum", "fminimum":"minimum", "fmaximum":"maximum", "fminimumnum":"minimumnum", "fmaximumnum":"maximumnum"}.get(op, op)
                intrinsic_op = op not in ("fadd", "fmul", "add", "mul", "and", "or", "xor")
                scalar = f"llvm.{scalar_op}.{suffix}"
                if intrinsic_op:
                    declarations.add(f"declare {t} @{scalar}({t}, {t})")
                for flags in (("", "reassoc ", "fast ") if fp else ("",)):
                    def binop(dest, a, b):
                        if intrinsic_op:
                            return f"%{dest} = call {flags}{t} @{scalar}({t} {a}, {t} {b})"
                        return f"%{dest} = {op} {flags}{t} {a}, {b}"
                    c = "3.0" if fp else "3"
                    d = "5.0" if fp else "5"
                    for pattern in ("direct", "left", "right", "both", "multiuse", "different_length"):
                        name = f"r4_red_{len(cases)}"
                        nb = n*2 if pattern == "different_length" else n
                        vb = f"<{nb} x {t}>"
                        redb = f"llvm.vector.reduce.{op}.v{nb}{suffix}"
                        declarations.add(f"declare {t} @{redb}({t}, {vb})" if start else f"declare {t} @{redb}({vb})")
                        lines = [f"%a = load {vt}, ptr %p, align 1", f"%b = load {vb}, ptr %q, align 1",
                                 f"%x = call {flags}{t} @{reduction}({start}{vt} %a)", f"%y = call {flags}{t} @{redb}({start}{vb} %b)"]
                        if pattern == "left":
                            lines += [binop("chain", "%x", c), binop("r", "%y", "%chain")]
                        elif pattern == "right":
                            lines += [binop("chain", "%y", c), binop("r", "%chain", "%x")]
                        elif pattern == "both":
                            lines += [binop("left", "%x", c), binop("right", "%y", d), binop("r", "%left", "%right")]
                        else:
                            lines += [binop("r", "%x", "%y")]
                        lines += [f"store {t} %r, ptr %out, align 1"]
                        if pattern == "multiuse":
                            lines += ["%extra = getelementptr i8, ptr %out, i64 16", f"store {t} %x, ptr %extra, align 1"]
                        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n"+"\n".join(lines)+"\nret void\n}")
                        cases.append((name, t, bits, n, nb, op, pattern))
    return "\n".join(sorted(declarations)+definitions), cases


def operation(op):
    if "min" in op:
        return min
    if "max" in op:
        return max
    return {"add":operator.add, "fadd":operator.add, "mul":operator.mul, "fmul":operator.mul,
            "and":operator.and_, "or":operator.or_, "xor":operator.xor}[op]


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-disable-expand-reductions"),
                                     ("-O3", "-disable-cgp", "-disable-expand-reductions", "-mcpu=haswell")])
def test_matching_reduction_chains_and_use_guards(run_cli, tmp_path, options):
    ir, cases = reduction_chains_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, t, bits, n, nb, op, pattern in cases:
        fp = t in ("float", "double")
        ty = ctypes.c_float if t == "float" else ctypes.c_double if t == "double" else {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        mask = (1<<bits)-1
        for seed in (0, 1):
            a = [(-2, -1, 1, 2)[(j+seed)%4] for j in range(n)]
            b = [(2, 1, -1, -2)[(j+seed)%4] for j in range(nb)]
            if not fp:
                a, b = [x&mask for x in a], [x&mask for x in b]
            fnop = operation(op)
            def reduce(xs):
                if op in ("smin", "smax"):
                    xs = [signed(x, bits) for x in xs]
                value = functools.reduce(fnop, xs)
                return value if fp or op in ("smin", "smax") else value&mask
            x, y = reduce(a), reduce(b)
            if pattern == "left":
                result = fnop(y, fnop(x, 3))
            elif pattern == "right":
                result = fnop(fnop(y, 3), x)
            elif pattern == "both":
                result = fnop(fnop(x, 3), fnop(y, 5))
            else:
                result = fnop(x, y)
            if not fp:
                result, x = result&mask, x&mask
            aa, bb = (ty*n)(*a), (ty*nb)(*b)
            out = (ctypes.c_ubyte*32)(*([0xcc]*32))
            fn(aa, bb, out)
            expected = bytearray([0xcc]*32)
            expected[:bits//8] = bytes(ty(result))
            if pattern == "multiuse":
                expected[16:16+bits//8] = bytes(ty(x))
            assert bytes(out) == expected, (name, seed)
