"""Narrow sign-in-register nodes formed from paired shifts."""
import ctypes
import re

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions,cases = [],[]
    for src,ext,dst in ((64,7,16),(64,8,32),(64,16,32),(32,3,16),(32,8,16)):
        for n in (1,4,8):
            st = f"i{src}" if n == 1 else f"<{n} x i{src}>"
            dt = f"i{dst}" if n == 1 else f"<{n} x i{dst}>"
            amount = str(src-ext) if n == 1 else "<"+", ".join(f"i{src} {src-ext}" for _ in range(n))+">"
            for keep in (False,True):
                name = f"r8_inregtrunc_{len(cases)}"
                lines = [f"%x = load {st}, ptr %p, align 1",f"%left = shl {st} %x, {amount}",
                         f"%right = ashr {st} %left, {amount}",f"%r = trunc {st} %right to {dt}",
                         f"store {dt} %r, ptr %out, align 1"]
                if keep:
                    lines.append(f"store {st} %right, ptr %extra, align 1")
                definitions.append(f"define void @{name}(ptr %p,ptr %out,ptr %extra) {{\n"+"\n".join(lines)+"\nret void\n}")
                cases.append((name,src,ext,dst,n,keep))
    return "\n".join(definitions),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_shifts_form_narrow_sign_extension(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,
                          "-combiner-topological-sorting=true")
    buf = ctypes.c_ubyte*128
    for name,src,ext,dst,n,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        for seed in (0,(1 << src)-1,1 << (ext-1)):
            values = [(seed+j*37)&((1 << src)-1) for j in range(n)]
            def pack(xs,bits):
                return b"".join((x&((1 << bits)-1)).to_bytes(bits//8,"little") for x in xs)
            p,out,extra = buf(*pack(values,src)),buf(*([0xcd]*128)),buf(*([0xa5]*128))
            expected = [signed(x,ext) for x in values]
            fn(p,out,extra)
            data = pack(expected,dst)
            assert bytes(out) == data+bytes([0xcd])*(128-len(data)),(name,seed)
            other = pack(expected,src)
            assert bytes(extra) == (other+bytes([0xa5])*(128-len(other))
                                    if keep else bytes([0xa5])*128),(name,seed)


def test_avx512_prefers_sext_inreg_before_truncation(run_cli,tmp_path):
    ir,cases = module()
    source = tmp_path/"inreg.ll"
    source.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu","-mcpu=skylake-avx512",
                     "-O2","-disable-cgp","-fast-isel=false",
                     "-combiner-topological-sorting=true","-verify-machineinstrs",
                     str(source),"-o","-")
    assert result.exit_code == 0,result.stderr
    assert re.findall(r"^(r8_inregtrunc_\d+):",result.stdout,re.M) == [x[0] for x in cases]
    assert re.findall(r"^\s*(retq)\s*$",result.stdout,re.M) == ["retq"]*len(cases)
    assert "vpmov" in result.stdout
