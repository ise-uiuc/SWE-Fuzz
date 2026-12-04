"""Insert whole and partial subvectors into concatenations."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,n in ((8,16),(16,8),(32,4),(64,4),(32,8)):
        t,half = f"<{2*n} x i{bits}>",f"<{n} x i{bits}>"
        catmask = "<"+", ".join(f"i32 {i}" for i in range(2*n))+">"
        for k in (n,n//2,1):
            sub = f"<{k} x i{bits}>"
            ins = f"llvm.vector.insert.v{2*n}i{bits}.v{k}i{bits}"
            decls.add(f"declare {t} @{ins}({t}, {sub}, i64 immarg)")
            for index in (0,n,2*n-k):
                for keep in (False,True):
                    name = f"r9_catins_{len(cases)}"
                    body = [f"%a = load {half}, ptr %pa, align 1",f"%b = load {half}, ptr %pb, align 1",f"%c = load {sub}, ptr %pc, align 1",
                            f"%cat = shufflevector {half} %a, {half} %b, <{2*n} x i32> {catmask}",
                            f"%r = call {t} @{ins}({t} %cat, {sub} %c, i64 {index})",f"store {t} %r, ptr %out, align 1"]
                    if keep:
                        body.append(f"store {t} %cat, ptr %extra, align 1")
                    defs.append(f"define void @{name}(ptr %pa,ptr %pb,ptr %pc,ptr %out,ptr %extra) {{\n"+"\n".join(body)+"\nret void\n}")
                    cases.append((name,bits,n,k,index,keep))
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_concat_subvector_replacement(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    for name,bits,n,k,index,keep in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        a,b,c = list(range(n)),list(range(51,51+n)),list(range(121,121+k))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        out,extra = (ty*(2*n+1))(*([91]*(2*n+1))),(ty*(2*n+1))(*([93]*(2*n+1)))
        fn((ty*n)(*a),(ty*n)(*b),(ty*k)(*c),out,extra)
        expected = a+b
        expected[index:index+k] = c
        assert list(out) == expected+[91],name
        assert list(extra) == (a+b+[93] if keep else [93]*(2*n+1)),name
