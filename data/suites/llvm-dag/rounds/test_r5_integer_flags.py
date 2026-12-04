"""Arithmetic rewrites with live intermediates and partial no-wrap flags."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, cases = [], []

    def add(bits, n, body, oracle, extra=None):
        name = f"r5_flags_{len(cases)}"
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        loads = "\n".join(f"%{x} = load {vt}, ptr %p{x}, align 1" for x in "abc")
        tail = f"store {vt} %r, ptr %out, align 1"
        if extra:
            tail += f"\n%more = getelementptr i8, ptr %out, i64 128\nstore {vt} %{extra[0]}, ptr %more, align 1"
        definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{loads}\n{body}\n{tail}\nret void\n}}")
        cases.append((name, bits, n, oracle, extra))

    for bits, n in ((32, 1), (64, 1), (16, 8), (32, 4), (64, 2), (32, 8)):
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        def const(k):
            return str(k) if n == 1 else "<" + ", ".join(f"i{bits} {k}" for _ in range(n)) + ">"
        zero = const(0)
        # Keep the first addition live so that folding it into the multiply
        # is not possible before the outer addition is visited.
        for flags in (("",)*4, ("nuw ",)*4, ("nuw nsw ",)*4,
                      ("nuw ", "nuw nsw ", "", "nuw "),
                      ("nsw ",)*4, ("nuw nsw ", "nuw ", "nuw nsw ", "nuw nsw ")):
            for middle in (False, True):
                body = f"%x = add {flags[0]}{vt} %a, {const(9)}\n%mul = mul {flags[1]}{vt} %x, {const(7)}\n"
                if middle:
                    body += f"%sum = add {flags[2]}{vt} %mul, %b\n"
                body += f"%r = add {flags[3]}{vt} {'%sum' if middle else '%mul'}, {const(11)}"
                add(bits, n, body, lambda a,b,c,m=middle: (a+9)*7+(b if m else 0)+11,
                    ("x", lambda a,b,c:a+9))

        # Known high zeroes allow changing an otherwise illegal add immediate.
        if bits == 64:
            for k, sh in ((0xffffffff, 32), (0x7fffffffffffffff, 1), (0x100000000, 31)):
                body = f"%x = add {vt} %a, {const(k)}\n%s = lshr {vt} %b, {const(sh)}\n%r = and {vt} %x, %s"
                add(bits, n, body, lambda a,b,c,k=k,sh=sh:(a+k)&(b>>sh))

        bt = "i1" if n == 1 else f"<{n} x i1>"
        for logic in ("and", "or"):
            for form in ("conditions", "nested", "existing"):
                conds = f"%ca = icmp ult {vt} %a, %b\n%cb = icmp eq {vt} %b, %c\n"
                if form == "nested":
                    body = conds + (f"%inner = select {bt} %cb, {vt} %a, {vt} %b\n%r = select {bt} %ca, {vt} %inner, {vt} %b" if logic == "and" else
                                    f"%inner = select {bt} %cb, {vt} %a, {vt} %b\n%r = select {bt} %ca, {vt} %a, {vt} %inner")
                else:
                    body = conds + f"%both = {logic} {bt} %ca, %cb\n%inner = select {bt} %cb, {vt} %a, {vt} %b\n%r = select {bt} %both, {vt} %a, {vt} %b"
                add(bits, n, body, lambda a,b,c,logic=logic:a if ((a<b and b==c) if logic=="and" else (a<b or b==c)) else b,
                    ("inner", lambda a,b,c:a if b==c else b) if form == "existing" else None)

        for pred in ("nuw", "nsw", ""):
            body = f"%x = and {vt} %a, {const(15)}\n%r = sub {pred+' ' if pred else ''}{vt} {const(31)}, %x"
            add(bits, n, body, lambda a,b,c:31-(a&15))
        for shift in ("lshr", "ashr"):
            body = f"%x = {shift} {vt} %a, {const(bits-1)}\n%r = sub {vt} {zero}, %x"
            add(bits, n, body, lambda a,b,c,bits=bits,shift=shift: -(a>>(bits-1)) if shift=="lshr" else -(signed(a,bits)>>(bits-1)))

    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_arithmetic_flags_and_select_reuse(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte * 256
    for name, bits, n, oracle, extra in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4
        fn.restype = None
        mask = (1 << bits)-1
        for seed in (0, 1, 31, 193):
            values = [[seed+j*13+k*7 for j in range(n)] for k in range(3)]
            # Include equality so both sides of the boolean select are checked.
            if seed == 31:
                values[2] = values[1][:]
            def pack(xs):
                return b"".join((x & mask).to_bytes(bits//8, "little") for x in xs)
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
            assert bytes(out) == expected, (name, seed)
