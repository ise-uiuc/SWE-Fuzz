"""Exact packed averages of constants, bounded inputs, and no-wrap additions."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module(wide=True):
    definitions, declarations, cases = [], set(), []
    for bits,n in ((8,16),(16,8),(8,32),(16,16)):
        if not wide and bits*n > 128:
            continue
        vt = f"<{n} x i{bits}>"
        def const(k):
            return "<"+", ".join(f"i{bits} {k}" for _ in range(n))+">"
        prefix = f"%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n"
        def add(body,oracle):
            name = f"r5_avg_{len(cases)}"
            definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{prefix}{body}\nstore {vt} %r, ptr %out, align 1\nret void\n}}")
            cases.append((name,bits,n,oracle))
        intrinsic = f"llvm.x86.{'sse2' if n*bits == 128 else 'avx2'}.pavg.{'b' if bits == 8 else 'w'}"
        declarations.add(f"declare {vt} @{intrinsic}({vt},{vt})")
        for k in (0,1,13,(1<<bits)-1):
            for left in (False,True):
                x,y = (const(k),"%a") if left else ("%a",const(k))
                add(f"%r = call {vt} @{intrinsic}({vt} {x}, {vt} {y})",lambda a,b,k=k:(a+k+1)//2)
            add(f"%r = call {vt} @{intrinsic}({vt} {const(k)}, {vt} {const(37)})",lambda a,b,k=k:(k+38)//2)
        add(f"%r = call {vt} @{intrinsic}({vt} %a, {vt} %a)",lambda a,b:a)
        for signed_avg in (False,True):
            shift = "ashr" if signed_avg else "lshr"
            for mode in ("left_nonzero","right_nonzero","both_nonzero","add_one_left","add_one_right","add_then_one","nonnegative"):
                lines = []
                x,y = "%a","%b"
                def operands(a,b,mode=mode,bits=bits):
                    if mode.endswith("nonzero"):
                        if mode in ("left_nonzero","both_nonzero"):a |= 1
                        if mode in ("right_nonzero","both_nonzero"):b |= 1
                    elif mode == "nonnegative":
                        a &= (1<<(bits-1))-1
                        b &= (1<<(bits-1))-1
                    else:
                        a &= 31
                        b &= 31
                        if mode == "add_one_left":a += 1
                        if mode == "add_one_right":b += 1
                        if mode == "add_then_one":a,b = a+b,1
                    return a,b
                if mode.endswith("nonzero"):
                    if mode in ("left_nonzero","both_nonzero"):
                        lines.append(f"%x = or {vt} %a, {const(1)}");x = "%x"
                    if mode in ("right_nonzero","both_nonzero"):
                        lines.append(f"%y = or {vt} %b, {const(1)}");y = "%y"
                elif mode == "nonnegative":
                    lines += [f"%x = and {vt} %a, {const((1<<(bits-1))-1)}",f"%y = and {vt} %b, {const((1<<(bits-1))-1)}"]
                    x,y = "%x","%y"
                else:
                    lines += [f"%ax = and {vt} %a, {const(31)}",f"%by = and {vt} %b, {const(31)}"]
                    x,y = "%ax","%by"
                    if mode == "add_one_left":lines.append(f"%x = add nuw nsw {vt} %ax, {const(1)}");x = "%x"
                    if mode == "add_one_right":lines.append(f"%y = add nuw nsw {vt} %by, {const(1)}");y = "%y"
                    if mode == "add_then_one":lines.append(f"%x = add nuw nsw {vt} %ax, %by");x,y = "%x",const(1)
                lines += [f"%xor = xor {vt} {x}, {y}",f"%half = {shift} {vt} %xor, {const(1)}",f"%both = and {vt} {x}, {y}",f"%r = add {vt} %both, %half"]
                def oracle(a,b,operands=operands,bits=bits,signed_avg=signed_avg):
                    a,b = operands(a,b)
                    if signed_avg:a,b = signed(a,bits),signed(b,bits)
                    return (a+b)//2
                add("\n".join(lines),oracle)
    return "\n".join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize("options", [("-O2","-disable-cgp","-mcpu=haswell"), ("-O3","-disable-cgp","-mcpu=core2")])
def test_average_constants_and_known_operand_bits(run_cli,tmp_path,options):
    ir,cases = module(wide="-mcpu=core2" not in options)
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
            b = [(seed+j*19+11)&mask for j in range(n)]
            pp,qq,out = array(*pack(a)),array(*pack(b)),array(*([0xcc]*128))
            expected = pack([oracle(x,y) for x,y in zip(a,b)])
            fn(pp,qq,out)
            assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),(name,seed)
