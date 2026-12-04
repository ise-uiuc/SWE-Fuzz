"""Saturating vector subtraction with lane-specific and widened thresholds."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions,cases = [],[]
    for bits,n in ((8,16),(16,8),(8,32),(16,16),(32,4),(32,8)):
        vt,bt,wt = f"<{n} x i{bits}>",f"<{n} x i1>",f"<{n} x i64>"
        full = (1 << bits)-1
        constants = [1,3,1 << (bits-1),full]*(n//4)
        def c(xs):
            return "<"+", ".join(f"i{bits} {x}" for x in xs)+">"
        for kind in ("sign","constant","bad_constant","variable","wide"):
            for keep in (False,True):
                for swap in (False,True):
                    name = f"r8_satsel_{len(cases)}"
                    body = [f"%a = load {vt}, ptr %p, align 1"]
                    if kind == "sign":
                        body += [f"%v = xor {vt} %a, {c([1 << (bits-1)]*n)}",
                                 f"%cond = icmp {'sge' if swap else 'slt'} {vt} %a, zeroinitializer"]
                    elif kind in ("constant","bad_constant"):
                        delta = 1 if kind == "constant" else 2
                        body += [f"%v = add {vt} %a, {c([-x for x in constants])}",
                                 f"%cond = icmp {'ule' if swap else 'ugt'} {vt} %a, {c([(x-delta)&full for x in constants])}"]
                    elif kind == "variable":
                        body += [f"%b = load {vt}, ptr %q, align 1",f"%v = sub {vt} %a, %b",
                                 f"%cond = icmp {'ult' if swap else 'uge'} {vt} %a, %b"]
                    else:
                        body += [f"%left = zext {vt} %a to {wt}",f"%right = load {wt}, ptr %q, align 1",
                                 f"%sub = sub {wt} %left, %right",f"%v = trunc {wt} %sub to {vt}",
                                 f"%cond = icmp {'ult' if swap else 'uge'} {wt} %left, %right"]
                    x,y = ("zeroinitializer","%v") if swap else ("%v","zeroinitializer")
                    body += [f"%r = select {bt} %cond, {vt} {x}, {vt} {y}",f"store {vt} %r, ptr %out, align 1"]
                    if keep:
                        body.append(f"store {vt} %v, ptr %extra, align 1")
                    definitions.append(f"define void @{name}(ptr %p,ptr %q,ptr %out,ptr %extra) {{\n"+"\n".join(body)+"\nret void\n}")
                    cases.append((name,bits,n,kind,keep,constants))
    return "\n".join(definitions),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_lane_threshold_saturating_selects(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*512
    for name,bits,n,kind,keep,constants in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        full = (1 << bits)-1
        for seed in (0,full,1 << (bits-1)):
            a = [(seed+j*37)&full for j in range(n)]
            b = [(full+1 if j%3 == 0 else (j*19)&full) if kind == "wide" else (j*19)&full for j in range(n)]
            def pack(xs,width):
                return b"".join((x&((1 << width)-1)).to_bytes(width//8,"little") for x in xs)
            p,q = buf(*pack(a,bits)),buf(*pack(b,64 if kind == "wide" else bits))
            out,extra = buf(*([0xcd]*512)),buf(*([0xa5]*512))
            values,result = [],[]
            for j,x in enumerate(a):
                y = (1 << (bits-1)) if kind == "sign" else constants[j] if kind in ("constant","bad_constant") else b[j]
                raw = (x-y)&full
                active = signed(x,bits)<0 if kind == "sign" else x>((y-(1 if kind == "constant" else 2))&full) if kind in ("constant","bad_constant") else x>=y
                values.append(raw)
                result.append(raw if active else 0)
            fn(p,q,out,extra)
            data = pack(result,bits)
            assert bytes(out) == data+bytes([0xcd])*(512-len(data)),(name,seed)
            other = pack(values,bits)
            assert bytes(extra) == (other+bytes([0xa5])*(512-len(other))
                                    if keep else bytes([0xa5])*512),(name,seed)
