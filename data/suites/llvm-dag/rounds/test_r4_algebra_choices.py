"""Nested subtract, min/max negation, and overflow-select folds through llc."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def algebra_module():
    definitions, declarations, cases = [], set(), []

    def add(bits, n, body, oracle, extra=None):
        name = f"r4_algebra_{len(cases)}"
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        loads = "\n".join(f"%{x} = load {vt}, ptr %p{x}, align 1" for x in "abc")
        tail = f"store {vt} %r, ptr %out, align 1"
        if extra:
            tail += f"\n%more = getelementptr i8, ptr %out, i64 128\nstore {vt} %{extra[0]}, ptr %more, align 1"
        definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{loads}\n{body}\n{tail}\nret void\n}}")
        cases.append((name, bits, n, oracle, extra))

    for bits, n in ((8, 1), (16, 1), (32, 1), (64, 1), (8, 16), (16, 8), (32, 4), (64, 2), (16, 16), (32, 8)):
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        bt = "i1" if n == 1 else f"<{n} x i1>"
        zero = "0" if n == 1 else "zeroinitializer"
        one = "1" if n == 1 else "<" + ", ".join(f"i{bits} 1" for _ in range(n)) + ">"
        patterns = [
            (f"%x = add {vt} %b, %c\n%y = add {vt} %a, %x\n%r = sub {vt} %y, %b", lambda a, b, c: a+c),
            (f"%x = sub {vt} %b, %c\n%y = add {vt} %a, %x\n%r = sub {vt} %y, %b", lambda a, b, c: a-c),
            (f"%x = sub {vt} %b, %c\n%y = sub {vt} %a, %x\n%r = sub {vt} %y, %c", lambda a, b, c: a-b),
            (f"%x = sub {vt} %b, %c\n%r = sub {vt} %a, %x", lambda a, b, c: a-b+c),
            (f"%x = and {vt} %a, %b\n%r = sub {vt} %a, %x", lambda a, b, c: a-(a&b)),
            (f"%neg = sub {vt} {zero}, %b\n%x = mul {vt} %neg, %c\n%r = sub {vt} %a, %x", lambda a, b, c: a+b*c),
            (f"%x = sub {vt} %a, %b\n%r = sub {vt} %x, {one}", lambda a, b, c: a-b-1),
        ]
        for body, oracle in patterns:
            add(bits, n, body, oracle)
            # Preserve the subexpression to test both sides of one-use guards.
            if "%x =" in body:
                def intermediate(a, b, c, body=body, vt=vt):
                    if "%x = add" in body:
                        return b+c
                    if "%x = and" in body:
                        return a&b
                    if "%x = mul" in body:
                        return -b*c
                    return a-b if f"%x = sub {vt} %a" in body else b-c
                add(bits, n, body, oracle, ("x", intermediate))

        suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
        for op in ("smin", "smax", "umin", "umax"):
            declarations.add(f"declare {vt} @llvm.{op}.{suffix}({vt}, {vt})")
            def minmax(a, b, op=op, bits=bits):
                if op[0] == "s":
                    a, b = signed(a, bits), signed(b, bits)
                return min(a, b) if op.endswith("min") else max(a, b)
            body = f"%neg = sub {vt} {zero}, %a\n%x = call {vt} @llvm.{op}.{suffix}({vt} %a, {vt} %neg)\n%r = sub {vt} {zero}, %x"
            add(bits, n, body, lambda a, b, c, mm=minmax, bits=bits: -mm(a, (-a)&((1<<bits)-1)))

        for pred in ("ult", "uge"):
            lhs, rhs = (zero, "%b") if pred == "ult" else ("%b", zero)
            body = f"%cmp = icmp {pred} {vt} %a, %b\n%x = select {bt} %cmp, {vt} {lhs}, {vt} {rhs}\n%r = sub {vt} %a, %x"
            add(bits, n, body, lambda a, b, c: a if a<b else a-b)

        if n == 1:
            declarations.add(f"declare {{ {vt}, i1 }} @llvm.usub.with.overflow.{suffix}({vt}, {vt})")
            for inverse in (False, True):
                x, y = ("%sub", "%back") if inverse else ("%back", "%sub")
                body = f"%pair = call {{ {vt}, i1 }} @llvm.usub.with.overflow.{suffix}({vt} %a, {vt} %b)\n%sub = extractvalue {{ {vt}, i1 }} %pair, 0\n%ov = extractvalue {{ {vt}, i1 }} %pair, 1\n%back = sub {vt} %b, %a\n%r = select i1 %ov, {vt} {x}, {vt} {y}"
                add(bits, n, body, lambda a, b, c, inverse=inverse: -abs(a-b) if inverse else abs(a-b))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_nested_subtractions_and_overflow_selects(run_cli, tmp_path, options):
    ir, cases = algebra_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte * 256
    for name, bits, n, oracle, extra in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4
        fn.restype = None
        mask = (1<<bits)-1
        for seed in (0, 1, mask//3, 1<<(bits-1), mask):
            values = [[(seed+j*37+k*k*13)&mask for j in range(n)] for k in range(3)]
            def pack(xs):
                return b"".join((x&mask).to_bytes(bits//8, "little") for x in xs)
            inputs = [array(*pack(xs)) for xs in values]
            out = array(*([0xcc]*256))
            expected = bytearray([0xcc]*256)
            triples = list(zip(*values))
            main = pack([oracle(*xs) for xs in triples])
            expected[:len(main)] = main
            if extra:
                other = pack([extra[1](*xs) for xs in triples])
                expected[128:128+len(other)] = other
            fn(*inputs, out)
            assert bytes(out) == expected, (name, bits, seed)
