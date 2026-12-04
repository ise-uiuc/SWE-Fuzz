"""Exact x87 and software quad-precision checks through scalar legalization."""
import ctypes
import math
import struct

import pytest

from test_r1_scalar import compile_library


def encode_extended(value, bits):
    sign = int(math.copysign(1., value) < 0)
    if value == 0:
        return (sign << (bits-1)).to_bytes(bits//8, "little")
    fraction, exponent = math.frexp(abs(value))
    if bits == 80:
        word = (int(fraction*(1<<64)) |
                ((exponent-1+16383) << 64) | (sign << 79))
    else:
        word = (int((fraction*2-1)*(1<<112)) |
                ((exponent-1+16383) << 112) | (sign << 127))
    return word.to_bytes(bits//8, "little")


def module():
    definitions, declarations, cases = [], set(), []
    for vt,bits,suffix in (("x86_fp80",80,"f80"), ("fp128",128,"f128")):
        for op in ("fabs", "copysign"):
            declarations.add(f"declare {vt} @llvm.{op}.{suffix}({vt}" + (f", {vt}" if op == "copysign" else "") + ")")
        prefix = f"%x = fpext double %a to {vt}\n%y = fpext double %b to {vt}\n%z = fpext double %c to {vt}\n"
        def add(body, oracle, raw=False):
            name = f"r5_extfp_{len(cases)}"
            if raw:
                tail = f"%bc = bitcast {vt} %r to i{bits}\nstore i{bits} %bc, ptr %out, align 1"
            else:
                tail = f"%back = fptrunc {vt} %r to double\nstore double %back, ptr %out, align 1"
            definitions.append(f"define void @{name}(double %a, double %b, double %c, ptr %out) {{\n{prefix}{body}\n{tail}\nret void\n}}")
            cases.append((name, bits if raw else 64, oracle))
        for flags in ("", "contract ", "reassoc nsz ", "fast "):
            for op,fn in (("fadd",lambda a,b:a+b), ("fsub",lambda a,b:a-b),
                          ("fmul",lambda a,b:a*b), ("fdiv",lambda a,b:a/b)):
                add(f"%r = {op} {flags}{vt} %x, %y", lambda a,b,c,fn=fn:fn(a,b))
                add(f"%nx = fneg {vt} %x\n%ny = fneg {vt} %y\n%r = {op} {flags}{vt} %nx, %ny",
                    lambda a,b,c,fn=fn:fn(-a,-b))
            add(f"%mul = fmul {flags}{vt} %x, %y\n%r = fsub {flags}{vt} %z, %mul",lambda a,b,c:c-a*b)
            add(f"%plus = fadd {flags}{vt} %x, %x\n%r = fmul {flags}{vt} %plus, %y",lambda a,b,c:2*a*b)
        for pred,fn in (("olt",lambda a,b:a<b), ("oge",lambda a,b:a>=b), ("oeq",lambda a,b:a==b), ("une",lambda a,b:a!=b)):
            add(f"%cmp = fcmp {pred} {vt} %x, %y\n%r = select i1 %cmp, {vt} %x, {vt} %y",lambda a,b,c,fn=fn:a if fn(a,b) else b)
        add(f"%r = fneg {vt} %x",lambda a,b,c:-a,True)
        add(f"%r = call {vt} @llvm.fabs.{suffix}({vt} %x)",lambda a,b,c:abs(a),True)
        add(f"%r = call {vt} @llvm.copysign.{suffix}({vt} %x, {vt} %y)",lambda a,b,c:math.copysign(a,b),True)
        # Constant magnitude copysign followed by bitcast reaches the
        # combiner before integer legalization splits the representation.
        add(f"%constant = fpext double 3.0 to {vt}\n%r = call {vt} @llvm.copysign.{suffix}({vt} %constant, {vt} %y)",lambda a,b,c:math.copysign(3.,b),True)
    return "\n".join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize("options", [("-O2","-disable-cgp"), ("-O3","-disable-cgp","-mcpu=haswell")])
def test_extended_precision_arithmetic_and_integer_bitcasts(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    array = ctypes.c_ubyte*32
    for name,bits,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_double]*3+[ctypes.c_void_p]
        fn.restype = None
        for triple in ((2.,4.,16.),(-4.,2.,8.),(0.5,-8.,32.),(-0.5,16.,-2.)):
            out = array(*([0xcc]*32))
            value = oracle(*triple)
            expected = struct.pack("<d",value) if bits == 64 else encode_extended(value,bits)
            fn(*triple,out)
            assert bytes(out) == expected+bytes([0xcc])*(32-len(expected)),(name,triple)
