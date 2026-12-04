"""Nested selects and subtract/bit-count combines through executable objects."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, cases, declarations = [], [], set()
    for bits, lanes in ((8, 1), (16, 1), (32, 1), (64, 1), (8, 16),
                        (16, 8), (32, 4), (64, 2), (32, 8)):
        vt = f"i{bits}" if lanes == 1 else f"<{lanes} x i{bits}>"
        bt = "i1" if lanes == 1 else f"<{lanes} x i1>"
        suffix = f"i{bits}" if lanes == 1 else f"v{lanes}i{bits}"

        def const(x):
            return str(x) if lanes == 1 else "<" + ", ".join(f"i{bits} {x}" for _ in range(lanes)) + ">"

        def add(body, oracle, extra=None):
            name = f"r6_select_sub_{len(cases)}"
            prefix = "\n".join(f"%{x} = load {vt}, ptr %p{x}, align 1" for x in "abc")
            store = f"store {vt} %r, ptr %out, align 1"
            if extra is not None:
                store += f"\n%more = getelementptr i8, ptr %out, i64 128\nstore {vt} %inner, ptr %more, align 1"
            definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{prefix}\n{body}\n{store}\nret void\n}}")
            cases.append((name, bits, lanes, oracle, extra))

        # Preserve a second use of the inner select, so a DAG can reuse it
        # while normalizing a logical condition to a sequence of selects.
        for logic in ("and", "or"):
            for form in ("logic", "nested"):
                for keep in (False, True):
                    for scalar_condition in (False, True):
                        condty = "i1" if scalar_condition else bt
                        if scalar_condition:
                            conds = "%ca = load i8, ptr %pa, align 1\n%cb = load i8, ptr %pb, align 1\n%p = icmp ult i8 %ca, 128\n%q = icmp eq i8 %cb, 7"
                            pfn = lambda a, b, c: (a & 255) < 128
                            qfn = lambda a, b, c: (b & 255) == 7
                        else:
                            conds = f"%p = icmp slt {vt} %a, %c\n%q = icmp ult {vt} %b, %c"
                            pfn = lambda a, b, c, bits=bits: signed(a, bits) < signed(c, bits)
                            qfn = lambda a, b, c: b < c
                        body = conds + f"\n%inner = select {condty} %q, {vt} %a, {vt} %b"
                        if form == "logic":
                            body += f"\n%both = {logic} {condty} %p, %q\n%r = select {condty} %both, {vt} %a, {vt} %b"
                        else:
                            x, y = ("%inner", "%b") if logic == "and" else ("%a", "%inner")
                            body += f"\n%r = select {condty} %p, {vt} {x}, {vt} {y}"
                        def oracle(a, b, c, pfn=pfn, qfn=qfn, logic=logic):
                            p, q = pfn(a, b, c), qfn(a, b, c)
                            return a if (p and q if logic == "and" else p or q) else b
                        add(body, oracle, (lambda a, b, c, qfn=qfn: a if qfn(a, b, c) else b) if keep else None)
                        # Scalar-condition cases use splat inputs below.

        for intrinsic in ("smin", "smax", "umin", "umax"):
            declarations.add(f"declare {vt} @llvm.{intrinsic}.{suffix}({vt}, {vt})")
            for commute in (False, True):
                x, y = ("%neg", "%a") if commute else ("%a", "%neg")
                body = f"%neg = sub {vt} {const(0)}, %a\n%mm = call {vt} @llvm.{intrinsic}.{suffix}({vt} {x}, {vt} {y})\n%r = sub {vt} {const(0)}, %mm"
                def oracle(a, b, c, intrinsic=intrinsic, bits=bits):
                    neg = (-a) & ((1 << bits) - 1)
                    x, y = (signed(a, bits), signed(neg, bits)) if intrinsic[0] == "s" else (a, neg)
                    return -(min(x, y) if intrinsic.endswith("min") else max(x, y))
                add(body, oracle)

        for shiftop in ("ashr", "lshr"):
            add(f"%s = {shiftop} {vt} %a, {const(bits-1)}\n%r = sub {vt} {const(0)}, %s",
                lambda a, b, c, bits=bits, op=shiftop: -(signed(a, bits) >> (bits-1) if op == "ashr" else a >> (bits-1)))
        for pred in ("ult", "uge"):
            x, y = (const(0), "%b") if pred == "ult" else ("%b", const(0))
            add(f"%cmp = icmp {pred} {vt} %a, %b\n%sel = select {bt} %cmp, {vt} {x}, {vt} {y}\n%r = sub {vt} %a, %sel",
                lambda a, b, c: a - (b if a >= b else 0))
        for count in ("ctlz", "cttz"):
            declarations.add(f"declare {vt} @llvm.{count}.{suffix}({vt}, i1 immarg)")
            for poison in ("true", "false"):
                for pred in ("eq", "ne"):
                    x, y = (const(bits), "%cnt") if pred == "eq" else ("%cnt", const(bits))
                    body = f"%cnt = call {vt} @llvm.{count}.{suffix}({vt} %a, i1 {poison})\n%cmp = icmp {pred} {vt} %a, {const(0)}\n%r = select {bt} %cmp, {vt} {x}, {vt} {y}"
                    add(body, lambda a, b, c, bits=bits, count=count: bits if a == 0 else bits-a.bit_length() if count == "ctlz" else (a & -a).bit_length()-1)
        for negative in (False, True):
            for is_nuw in (False, True):
                # Only bit 7 can be set; subtraction has no inter-bit borrow.
                flag = "nuw " if is_nuw else ""
                k = (1 << bits)-1 if is_nuw else 1 << (bits-1)
                body = f"%m = and {vt} %a, {const(1 << (bits-1))}\n%r = sub {flag}{vt} {const(k)}, %m"
                if negative and is_nuw:
                    body = f"%m = and {vt} %a, {const(0)}\n%r = sub nuw {vt} {const(0)}, %m"
                    add(body, lambda a, b, c: 0)
                elif negative:
                    body = f"%m = and {vt} %a, {const(1 << (bits-1))}\n%r = sub {vt} {const(0)}, %m"
                    add(body, lambda a, b, c, bits=bits: -(a & (1 << (bits-1))))
                else:
                    add(body, lambda a, b, c, bits=bits, k=k: k-(a & (1 << (bits-1))))
    return "\n".join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp", "-mcpu=x86-64"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_nested_selects_minmax_and_count_guards(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte * 256
    for name, bits, lanes, oracle, extra in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 4
        fn.restype = None
        mask = (1 << bits)-1
        for triple in ((0, 7, 19), (1, 7, 0), (mask, 3, mask//2),
                       (1 << (bits-1), 7, mask), (mask//3, mask//5, mask//7)):
            data = [raw(*((x.to_bytes(bits//8, "little"))*lanes)) for x in triple]
            out = raw(*([0xcc]*256))
            fn(*data, out)
            expected = bytearray([0xcc]*256)
            result = (oracle(*triple) & mask).to_bytes(bits//8, "little")*lanes
            expected[:len(result)] = result
            if extra:
                value = (extra(*triple) & mask).to_bytes(bits//8, "little")*lanes
                expected[128:128+len(value)] = value
            assert bytes(out) == expected, (name, triple)
