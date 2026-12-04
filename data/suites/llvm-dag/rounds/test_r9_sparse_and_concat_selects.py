"""Sparse widened build-vectors and constant selects between concatenations."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def sparse_module():
    defs,cases = [],[]
    for small,wide,n in ((8,16,8),(8,32,4),(8,64,2),(16,32,4),(16,64,2),(32,64,2),(8,32,8),(16,64,4)):
        count = n*wide//small
        st,dt = f"<{count} x i{small}>",f"<{n} x i{wide}>"
        for srcidx in (0,1,count-1):
            for dstidx in (0,n-1):
                for keep in (False,True):
                    name = f"r9_sparseext_{len(cases)}"
                    body = [f"%a = load {st}, ptr %p, align 1",f"%b = load {st}, ptr %q, align 1",f"%v = xor {st} %a, %b",
                            f"%e = extractelement {st} %v, i32 {srcidx}",f"%z = zext i{small} %e to i{wide}",
                            f"%r = insertelement {dt} undef, i{wide} %z, i32 {dstidx}",f"store {dt} %r, ptr %out, align 1"]
                    if keep:
                        body.append(f"store {st} %v, ptr %extra, align 1")
                    defs.append(f"define void @{name}(ptr %p,ptr %q,ptr %out,ptr %extra) {{\n"+"\n".join(body)+"\nret void\n}")
                    cases.append((name,small,wide,n,srcidx,dstidx,keep))
    return "\n".join(defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_sparse_zero_extended_extracts(run_cli,tmp_path,cpu):
    ir,cases = sparse_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    p = bytes((j*29+7)&255 for j in range(128))
    q = bytes((j*37+181)&255 for j in range(128))
    for name,small,wide,n,srcidx,dstidx,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        out,extra = buf(*([0xcc]*128)),buf(*([0xa5]*128))
        fn(buf(*p),buf(*q),out,extra)
        v = bytes(a^b for a,b in zip(p,q))
        scalar = int.from_bytes(v[srcidx*small//8:(srcidx+1)*small//8],"little")
        assert bytes(out)[dstidx*wide//8:(dstidx+1)*wide//8] == scalar.to_bytes(wide//8,"little"),name
        size = n*wide//8
        assert bytes(out)[size:] == bytes([0xcc])*(128-size),name
        assert bytes(extra) == (v[:size]+bytes([0xa5])*(128-size) if keep else bytes([0xa5])*128),name


def select_module():
    defs,cases = [],[]
    for bits,n in ((8,16),(16,8),(32,4),(64,2),(32,8),(64,4)):
        half,t,mt = f"<{n} x i{bits}>",f"<{2*n} x i{bits}>",f"<{2*n} x i1>"
        cm = "<"+", ".join(f"i32 {j}" for j in range(2*n))+">"
        for mode in ("low","high","alternating","mixedlow","mixedhigh"):
            flags = [j<n for j in range(2*n)]
            if mode=='high':
                flags = [not x for x in flags]
            if mode=='alternating':
                flags = [bool(j%2) for j in range(2*n)]
            if mode=='mixedlow':
                flags[n//2] = False
            if mode=='mixedhigh':
                flags[n+n//2] = True
            mask = "<"+", ".join(f"i1 {str(x).lower()}" for x in flags)+">"
            name = f"r9_concatselect_{len(cases)}"
            body = [f"%a = load {half}, ptr %pa, align 1",f"%b = load {half}, ptr %pb, align 1",f"%c = load {half}, ptr %pc, align 1",f"%d = load {half}, ptr %pd, align 1",
                    f"%x = shufflevector {half} %a, {half} %b, <{2*n} x i32> {cm}",f"%y = shufflevector {half} %c, {half} %d, <{2*n} x i32> {cm}",
                    f"%r = select {mt} {mask}, {t} %x, {t} %y",f"store {t} %r, ptr %out, align 1"]
            defs.append(f"define void @{name}(ptr %pa,ptr %pb,ptr %pc,ptr %pd,ptr %out) {{\n"+"\n".join(body)+"\nret void\n}")
            cases.append((name,bits,n,flags))
    return "\n".join(defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_constant_selects_of_concatenated_vectors(run_cli,tmp_path,cpu):
    ir,cases = select_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    for name,bits,n,flags in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        a,b,c,d = [list(range(seed,seed+n)) for seed in (1,41,81,121)]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        out = (ty*(2*n+1))(*([71]*(2*n+1)))
        fn((ty*n)(*a),(ty*n)(*b),(ty*n)(*c),(ty*n)(*d),out)
        expected = [x if flag else y for x,y,flag in zip(a+b,c+d,flags)]
        assert list(out) == expected+[71],name
