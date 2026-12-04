"""Subtraction identities with shared, masked, and vector operands."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, declarations, cases = [], set(), []
    for bits in (8, 16, 32, 64):
        for n in (1, 2, 4, 8, 16):
            t = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
            bt = "i1" if n == 1 else f"<{n} x i1>"
            suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
            def c(x):
                return str(x) if n == 1 else "<" + ", ".join(f"i{bits} {x}" for _ in range(n)) + ">"
            patterns = [
                (f"%x = and {t} %a, {c(1 << (bits-1))}\n%r = sub {t} {c(0)}, %x", lambda a,b,c,bits=bits: a & (1 << (bits-1))),
                (f"%x = and {t} %a, %b\n%r = sub {t} %a, %x", lambda a,b,c: a & ~b),
                (f"%x = sub {t} {c(0)}, %b\n%y = mul {t} %x, %c\n%r = sub {t} %a, %y", lambda a,b,c: a+b*c),
                (f"%x = sub {t} %b, %c\n%y = add {t} %a, %x\n%r = sub {t} %y, %b", lambda a,b,c: a-c),
                (f"%x = sub {t} %b, %c\n%y = sub {t} %a, %x\n%r = sub {t} %y, %c", lambda a,b,c: a-b),
                (f"%x = lshr {t} %b, {c(bits-1)}\n%r = sub {t} %a, %x", lambda a,b,c,bits=bits: a-(b>>(bits-1))),
                (f"%x = shl {t} %b, {c(bits-1)}\n%r = sub {t} %a, %x", lambda a,b,c,bits=bits: a-(b<<(bits-1))),
                (f"%x = icmp ult {t} %b, %c\n%y = zext {bt} %x to {t}\n%r = sub {t} %a, %y", lambda a,b,c: a-int(b<c)),
                (f"%x = and {t} %b, {c(1)}\n%r = sub {t} {c(0)}, %x", lambda a,b,c: -(b&1)),
                (f"%x = sub {t} {c(0)}, %b\n%r = sub {t} %a, %x", lambda a,b,c: a+b),
            ]
            for mm in ("smin", "smax", "umin", "umax"):
                intrinsic = f"llvm.{mm}.{suffix}"
                declarations.add(f"declare {t} @{intrinsic}({t}, {t})")
                body = f"%x = sub {t} {c(0)}, %a\n%y = call {t} @{intrinsic}({t} %a, {t} %x)\n%r = sub {t} {c(0)}, %y"
                def oracle(a,b,c,mm=mm,bits=bits):
                    neg = -a & ((1 << bits)-1)
                    x,y = (signed(a,bits),signed(neg,bits)) if mm[0]=='s' else (a,neg)
                    return -(min(x,y) if mm.endswith('min') else max(x,y))
                patterns.append((body, oracle))
            for body, oracle in patterns:
                for keep in (False, True):
                    name = f"r9_sub_{len(cases)}"
                    lines = [f"%a = load {t}, ptr %pa, align 1", f"%b = load {t}, ptr %pb, align 1", f"%c = load {t}, ptr %pc, align 1", body,
                             f"store {t} %r, ptr %out, align 1"]
                    if keep:
                        lines.append(f"store {bt if '%x = icmp' in body else t} %x, ptr %extra, align 1")
                    definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out, ptr %extra) {{\n" + "\n".join(lines) + "\nret void\n}")
                    cases.append((name,bits,n,oracle))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_subtraction_operand_shapes(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu="+cpu)
    types = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}
    for name,bits,n,oracle in cases:
        mask = (1 << bits)-1
        vec = types[bits]*n
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        for seed in (0,1 << (bits-1),mask):
            aa = [(seed+37*j)&mask for j in range(n)]
            bb = [(seed^ (mask-13*j))&mask for j in range(n)]
            cc = [(11+seed+17*j)&mask for j in range(n)]
            out,extra = vec(),vec()
            fn(vec(*aa),vec(*bb),vec(*cc),out,extra)
            assert list(out) == [oracle(a,b,c)&mask for a,b,c in zip(aa,bb,cc)], (name,seed)
