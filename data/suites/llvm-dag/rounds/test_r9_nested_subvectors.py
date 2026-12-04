"""Explicit fixed-vector insert/extract intrinsics and overlapping inserts."""
import ctypes
import re

import pytest

from test_r1_scalar import compile_library


def module():
    defs, decls, cases = [], set(), []
    for bits,n,k in ((8,32,8),(16,16,4),(32,8,2),(64,8,2),(32,16,4),(8,64,16)):
        t,sub = f"<{n} x i{bits}>", f"<{k} x i{bits}>"
        ins = f"llvm.vector.insert.v{n}i{bits}.v{k}i{bits}"
        ext = f"llvm.vector.extract.v{k}i{bits}.v{n}i{bits}"
        decls.add(f"declare {t} @{ins}({t}, {sub}, i64 immarg)")
        decls.add(f"declare {sub} @{ext}({t}, i64 immarg)")
        for first in (0,k,n-k):
            for second in (0,k,n-k):
                for keep in (False,True):
                    name = f"r9_subvec_{len(cases)}"
                    lines = [f"%a = load {t}, ptr %pa, align 1",f"%b = load {sub}, ptr %pb, align 1",f"%c = load {sub}, ptr %pc, align 1",
                             f"%i = call {t} @{ins}({t} %a, {sub} %b, i64 {first})",
                             f"%j = call {t} @{ins}({t} %i, {sub} %c, i64 {second})",
                             f"%e = call {sub} @{ext}({t} %j, i64 {first})",
                             f"store {sub} %e, ptr %out, align 1"]
                    if keep:
                        lines.append(f"store {t} %j, ptr %extra, align 1")
                    defs.append(f"define void @{name}(ptr %pa,ptr %pb,ptr %pc,ptr %out,ptr %extra) {{\n"+"\n".join(lines)+"\nret void\n}")
                    cases.append((name,bits,n,k,first,second,keep))
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_fixed_subvector_intrinsics(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,
                          "-combiner-topological-sorting=false")
    for name,bits,n,k,first,second,keep in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        aa,bb,cc = list(range(n)),list(range(81,81+k)),list(range(141,141+k))
        out,extra = (ty*(k+1))(*([71]*(k+1))),(ty*(n+1))(*([73]*(n+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        fn((ty*n)(*aa),(ty*k)(*bb),(ty*k)(*cc),out,extra)
        expected = aa[:]
        expected[first:first+k] = bb
        expected[second:second+k] = cc
        assert list(out) == expected[first:first+k]+[71], name
        assert list(extra) == (expected+[73] if keep else [73]*(n+1)), name


def test_avx512_subvector_intrinsics(run_cli,tmp_path):
    ir,cases = module()
    src = tmp_path/"subvectors.ll"
    src.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu","-mcpu=skylake-avx512",
                     "-O2","-disable-cgp","-fast-isel=false","-verify-machineinstrs",str(src),"-o","-")
    assert result.exit_code == 0,result.stderr
    assert re.findall(r"^(r9_subvec_\d+):",result.stdout,re.M) == [c[0] for c in cases]
    assert re.findall(r"^\s*(retq)\s*$",result.stdout,re.M) == ["retq"]*len(cases)
