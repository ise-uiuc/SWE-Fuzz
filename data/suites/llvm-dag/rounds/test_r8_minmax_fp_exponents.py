"""Constant FP scaling by integer pow2 trees exercises inexpensive log2."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    definitions,declarations,cases = [],set(),[]
    for bits,ft,n in ((32,"float",1),(64,"double",1),(16,"float",4),
                       (32,"float",4),(32,"float",8),(64,"double",2),
                       (64,"double",4)):
        it = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        vt = ft if n == 1 else f"<{n} x {ft}>"
        bt = "i1" if n == 1 else f"<{n} x i1>"
        suffix = ("" if n == 1 else f"v{n}")+f"i{bits}"
        def c(x):
            return str(x) if n == 1 else "<"+", ".join(f"i{bits} {x}" for _ in range(n))+">"
        fc = "3.0" if n == 1 else "<"+", ".join(f"{ft} 3.0" for _ in range(n))+">"
        for mm in ("umin","umax"):
            declarations.add(f"declare {it} @llvm.{mm}.{suffix}({it},{it})")
        for kind in ("umin","umax","select","nested_shift","nested_minmax","bad_left","bad_right"):
            for conversion in ("uitofp","sitofp"):
                for op in ("fmul","fdiv"):
                    name = f"r8_exp_{len(cases)}"
                    body = [f"%x = load {it}, ptr %p, align 1",f"%y = load {it}, ptr %q, align 1",
                            f"%s = and {it} %x, {c(7)}",f"%t = and {it} %y, {c(7)}",
                            f"%a = shl nuw nsw {it} {c(1)}, %s",
                            f"%b = shl nuw nsw {it} {c(2)}, %t"]
                    if kind in ("umin","umax"):
                        body.append(f"%power = call {it} @llvm.{kind}.{suffix}({it} %a,{it} %b)")
                    elif kind in ("bad_left","bad_right"):
                        lhs,rhs = (c(3),"%b") if kind == "bad_left" else ("%a",c(3))
                        body.append(f"%power = call {it} @llvm.umin.{suffix}({it} {lhs},{it} {rhs})")
                    else:
                        body += [f"%cond = icmp ult {it} %x, %y",
                                 f"%sel = select {bt} %cond, {it} %a, {it} %b"]
                        if kind == "nested_shift":
                            body.append(f"%power = shl nuw nsw {it} %sel, {c(2)}")
                        elif kind == "nested_minmax":
                            body.append(f"%power = call {it} @llvm.umax.{suffix}({it} %sel,{it} {c(16)})")
                        else:
                            body.append(f"%power = add {it} %sel, {c(0)}")
                    body += [f"%fp = {conversion} {it} %power to {vt}",
                             f"%r = {op} {vt} {fc}, %fp",f"store {vt} %r, ptr %out, align 1","ret void"]
                    definitions.append(f"define void @{name}(ptr %p,ptr %q,ptr %out) {{\n"+"\n".join(body)+"\n}")
                    cases.append((name,bits,ft,n,kind,op))
    return "\n".join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_fp_exponents_of_pow2_trees(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    for name,bits,ft,n,kind,op in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        for seed in (0,7,37):
            a,b = [seed+j*11 for j in range(n)],[17-j*2 for j in range(n)]
            def pack(xs):
                return b"".join(x.to_bytes(bits//8,"little") for x in xs)
            p,q,out = buf(*pack(a)),buf(*pack(b)),buf(*([0xcd]*128))
            expected = []
            for x,y in zip(a,b):
                left,right = 1 << (x&7),2 << (y&7)
                value = min(left,right) if kind == "umin" else max(left,right) if kind == "umax" else min(3,right) if kind == "bad_left" else min(left,3) if kind == "bad_right" else left if x<y else right
                if kind == "nested_shift":
                    value *= 4
                if kind == "nested_minmax":
                    value = max(value,16)
                expected.append(3.*value if op == "fmul" else 3./value)
            data = struct.pack("<"+("f" if ft == "float" else "d")*n,*expected)
            fn(p,q,out)
            assert bytes(out) == data+bytes([0xcd])*(128-len(data)),(name,seed)
