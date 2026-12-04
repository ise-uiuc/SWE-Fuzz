"""High carryless products, reversed polynomials, and shifted extensions."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed
from test_r4_bitpacking import _clmul


def reverse(value, bits):
    return int(f"{value:0{bits}b}"[::-1],2)


def module():
    definitions, declarations, cases = [], set(), []
    for bits,n in ((16,1),(32,1),(64,1),(16,8),(32,4),(64,2),(32,8)):
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        smallbits = bits//2
        small = f"i{smallbits}" if n == 1 else f"<{n} x i{smallbits}>"
        suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
        def const(k):
            return str(k) if n == 1 else "<"+", ".join(f"i{bits} {k}" for _ in range(n))+">"
        declarations.add(f"declare {vt} @llvm.clmul.{suffix}({vt},{vt})")
        declarations.add(f"declare {vt} @llvm.bitreverse.{suffix}({vt})")
        declarations.add(f"declare {vt} @llvm.ctlz.{suffix}({vt},i1 immarg)")
        prefix = f"%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n"
        def add(body,oracle):
            name = f"r5_prodshift_{len(cases)}"
            definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{prefix}{body}\nstore {vt} %r, ptr %out, align 1\nret void\n}}")
            cases.append((name,bits,n,oracle))
        for sh in (smallbits-1,smallbits,smallbits+1):
            body = f"%na = trunc {vt} %a to {small}\n%nb = trunc {vt} %b to {small}\n%wa = zext {small} %na to {vt}\n%wb = zext {small} %nb to {vt}\n%mul = call {vt} @llvm.clmul.{suffix}({vt} %wa,{vt} %wb)\n%r = lshr {vt} %mul, {const(sh)}"
            add(body,lambda a,b,bits=bits,sb=smallbits,sh=sh:_clmul(a&((1<<sb)-1),b&((1<<sb)-1),bits)>>sh)
        for sh in (0,1,3):
            body = f"%ra = call {vt} @llvm.bitreverse.{suffix}({vt} %a)\n%rb = call {vt} @llvm.bitreverse.{suffix}({vt} %b)\n%mul = call {vt} @llvm.clmul.{suffix}({vt} %ra,{vt} %rb)\n%back = call {vt} @llvm.bitreverse.{suffix}({vt} %mul)\n%r = lshr {vt} %back, {const(sh)}"
            add(body,lambda a,b,bits=bits,sh=sh:reverse(_clmul(reverse(a,bits),reverse(b,bits),bits),bits)>>sh)
        for logic in ("and","or","xor"):
            for sh in (1,smallbits,bits-1):
                body = f"%nb = trunc {vt} %b to {small}\n%ext = zext {small} %nb to {vt}\n%left = shl {vt} %ext, {const(sh)}\n%combine = {logic} {vt} %a, %left\n%r = lshr {vt} %combine, {const(sh)}"
                def oracle(a,b,bits=bits,sb=smallbits,sh=sh,logic=logic):
                    x = ((b&((1<<sb)-1))<<sh)&((1<<bits)-1)
                    return {"and":a&x,"or":a|x,"xor":a^x}[logic]>>sh
                add(body,oracle)
        for k in (1,1<<(bits//2),1<<(bits-1)):
            for knownone in (False,True):
                body = f"%x = {'or' if knownone else 'and'} {vt} %a, {const(k)}\n%c = call {vt} @llvm.ctlz.{suffix}({vt} %x,i1 false)\n%r = lshr {vt} %c, {const(bits.bit_length()-1)}"
                add(body,lambda a,b,bits=bits,k=k,knownone=knownone:(bits-((a|k) if knownone else (a&k)).bit_length())>>(bits.bit_length()-1))
        # A sign-extended no-wrap addition used as a shifted address-like value.
        for live in (False,True):
            body = f"%na = trunc {vt} %a to {small}\n%bounded = and {small} %na, " + ("31" if n == 1 else "<"+", ".join(f"i{smallbits} 31" for _ in range(n))+">") + "\n"
            k = "7" if n == 1 else "<"+", ".join(f"i{smallbits} 7" for _ in range(n))+">"
            body += f"%sum = add nsw {small} %bounded, {k}\n%ext = sext {small} %sum to {vt}\n%shift = shl {vt} %ext, {const(3)}\n"
            body += f"%r = add {vt} %shift, %ext" if live else f"%r = add {vt} %shift, {const(0)}"
            add(body,lambda a,b,live=live:((a&31)+7)*(9 if live else 8))
    return "\n".join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize("options", [("-O2","-disable-cgp"), ("-O3","-disable-cgp","-mcpu=haswell")])
def test_polynomial_and_extension_shift_rewrites(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    array = ctypes.c_ubyte*128
    for name,bits,n,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        mask = (1<<bits)-1
        def pack(xs):
            return b"".join((x&mask).to_bytes(bits//8,"little") for x in xs)
        for seed in (0,mask,mask//3,1<<(bits-1)):
            a = [(seed+j*37)&mask for j in range(n)]
            b = [(mask//5+j*19)&mask for j in range(n)]
            pp,qq,out = array(*pack(a)),array(*pack(b)),array(*([0xcc]*128))
            expected = pack([oracle(x,y) for x,y in zip(a,b)])
            fn(pp,qq,out)
            assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),(name,seed)
