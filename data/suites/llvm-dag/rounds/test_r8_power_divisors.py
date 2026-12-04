"""Log2 construction for variable power-of-two selects and unsigned min/max."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, declarations, cases = [], set(), []
    for bits,n in ((8,1),(16,1),(32,1),(64,1),(16,8),(32,4),(64,2),(32,8)):
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        bt = "i1" if n == 1 else f"<{n} x i1>"
        suffix = ("" if n == 1 else f"v{n}") + f"i{bits}"
        def c(x):
            return str(x) if n == 1 else "<" + ", ".join(f"i{bits} {x}" for _ in range(n)) + ">"
        for intrinsic in ("umin","umax"):
            declarations.add(f"declare {vt} @llvm.{intrinsic}.{suffix}({vt}, {vt})")
        for kind in ("umin","umax","select","nested","cast"):
            for op in ("udiv","urem","sdiv","srem"):
                for flags in ("", "nuw nsw "):
                    name = f"r8_powdiv_{len(cases)}"
                    mask = bits//2-1
                    body = [f"%a = load {vt}, ptr %p, align 1",
                            f"%b = load {vt}, ptr %q, align 1",
                            f"%s = and {vt} %b, {c(mask)}",
                            f"%t = lshr {vt} %b, {c(bits//2)}",
                            f"%u = and {vt} %t, {c(mask)}",
                            f"%d0 = shl {flags}{vt} {c(1)}, %s",
                            f"%d1 = shl {flags}{vt} {c(2)}, %u"]
                    if kind in ("umin","umax"):
                        body.append(f"%d = call {vt} @llvm.{kind}.{suffix}({vt} %d0, {vt} %d1)")
                    elif kind in ("select","nested"):
                        body += [f"%cond = icmp slt {vt} %b, {c(0)}",
                                 f"%sel = select {bt} %cond, {vt} %d0, {vt} %d1"]
                        body.append(f"%d = shl nuw nsw {vt} %sel, {c(1)}" if kind == "nested" else f"%d = add {vt} %sel, {c(0)}")
                    else:
                        small = f"i{bits//2}" if n == 1 else f"<{n} x i{bits//2}>"
                        body += [f"%tr = trunc {vt} %d0 to {small}",
                                 f"%d = zext {small} %tr to {vt}"]
                    body += [f"%r = {op} {vt} %a, %d",
                             f"store {vt} %r, ptr %out, align 1", "ret void"]
                    definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n" + "\n".join(body) + "\n}")
                    cases.append((name,bits,n,kind,op))
    return "\n".join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_variable_pow2_minmax_and_select_divisors(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    for name,bits,n,kind,op in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        full = (1 << bits)-1
        for seed in (0,full,0x735b):
            a = [(seed+j*971+17)&full for j in range(n)]
            b = [(seed+j*37)&full for j in range(n)]
            def pack(xs):
                return b"".join((x&full).to_bytes(bits//8,"little") for x in xs)
            p,q,out = buf(*pack(a)),buf(*pack(b)),buf(*([0xcd]*128))
            expected = []
            for x,y in zip(a,b):
                d0 = 1 << (y & (bits//2-1))
                d1 = 2 << ((y >> (bits//2)) & (bits//2-1))
                d = min(d0,d1) if kind == "umin" else max(d0,d1) if kind == "umax" else d0 if kind == "cast" else d0 if signed(y,bits)<0 else d1
                if kind == "nested":
                    d *= 2
                if op.startswith("s"):
                    x = signed(x,bits)
                quotient = abs(x)//d * (-1 if x<0 else 1)
                expected.append(quotient if op.endswith("div") else x-quotient*d)
            fn(p,q,out)
            data = pack(expected)
            assert bytes(out) == data+bytes([0xcd])*(128-len(data)),(name,seed)
