"""Scalable intermediates which the combiner eliminates before legalization."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,k,n in ((8,16,32),(16,8,16),(32,4,8),(64,2,4),(32,4,4)):
        t,sub = f"<vscale x {n} x i{bits}>",f"<{k} x i{bits}>"
        ins = f"llvm.vector.insert.nxv{n}i{bits}.v{k}i{bits}"
        ext = f"llvm.vector.extract.v{k}i{bits}.nxv{n}i{bits}"
        decls.add(f"declare {t} @{ins}({t}, {sub}, i64 immarg)")
        decls.add(f"declare {sub} @{ext}({t}, i64 immarg)")
        for base in ("undef","poison"):
            for index in (0,k):
                name = f"r9_scalable_{len(cases)}"
                body = [f"%a = load {sub}, ptr %p, align 1",
                        f"%i = call {t} @{ins}({t} {base}, {sub} %a, i64 {index})",
                        f"%e = call {sub} @{ext}({t} %i, i64 {index})",
                        f"store {sub} %e, ptr %out, align 1"]
                defs.append(f"define void @{name}(ptr %p,ptr %out) {{\n"+"\n".join(body)+"\nret void\n}")
                cases.append((name,k*bits//8))
        name = f"r9_scalable_{len(cases)}"
        body = [f"%a = load i{bits}, ptr %p, align 1",
                f"%i = insertelement {t} poison, i{bits} %a, i32 0",
                f"%v = shufflevector {t} %i, {t} poison, <vscale x {n} x i32> zeroinitializer",
                f"%e = call {sub} @{ext}({t} %v, i64 0)",f"store {sub} %e, ptr %out, align 1"]
        defs.append(f"define void @{name}(ptr %p,ptr %out) {{\n"+"\n".join(body)+"\nret void\n}")
        cases.append((name,k*bits//8,bits//8,k))
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_scalable_intermediates_eliminated_before_legalization(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    for case in cases:
        name,size = case[:2]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        for seed in (0,173):
            p = bytes((j*37+seed)&255 for j in range(128))
            inp,out = buf(*p),buf(*([0xcc]*128))
            fn(inp,out)
            expected = p[:size] if len(case)==2 else p[:case[2]]*case[3]
            assert bytes(out) == expected+bytes([0xcc])*(128-size),name
            assert bytes(inp) == p,name
