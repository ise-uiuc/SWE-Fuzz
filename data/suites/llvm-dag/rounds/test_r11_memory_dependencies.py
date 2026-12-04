"""Wide split memory chains with aliasing and different relative alignments."""
import ctypes

import pytest

from test_r1_scalar import compile_library
from test_r2_memory_chains import aligned_bytes


def module():
    defs,cases = [],[]
    for bits,n in ((64,8),(64,16),(32,32),(16,64),(8,128)):
        vt = f'<{n} x i{bits}>'
        full = (1 << bits)-1
        for alignment in (1,16,64):
            for volatile in (False,True):
                for order in (False,True):
                    name = f'r11_memdep_{len(cases)}'
                    vol = 'volatile ' if volatile else ''
                    c = '<'+', '.join(f'i{bits} {full^ ((j*13)&full)}' for j in range(n))+'>'
                    first,second = ('%q','%p') if order else ('%p','%q')
                    defs.append(f'''define void @{name}(ptr %p,ptr %q,ptr %out) {{
%a = load {vol}{vt}, ptr {first}, align {alignment}
%b = xor {vt} %a, {c}
store {vol}{vt} %b, ptr {second}, align {alignment}
%c = load {vol}{vt}, ptr {first}, align {alignment}
%r = xor {vt} %a, %c
store {vt} %r, ptr %out, align 1
ret void
}}''')
                    cases.append((name,bits,n,order))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[
    ('-mcpu=x86-64','-combiner-global-alias-analysis=false','-combiner-tokenfactor-inline-limit=0'),
    ('-mcpu=haswell','-combiner-global-alias-analysis=true','-combiner-use-tbaa=false','-combiner-tokenfactor-inline-limit=2'),
    ('-mcpu=x86-64','-combiner-store-merge-dependence-limit=0','-combiner-topological-sorting=true'),
])
def test_split_load_store_alias_dependencies(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',*options)
    outbuf = ctypes.c_ubyte*256
    for name,bits,n,order in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        size = bits*n//8
        for offset in (0,64,256):
            initial = bytes((j*37+19)&255 for j in range(768))
            owner,p = aligned_bytes(initial)
            q = ctypes.c_void_p(ctypes.addressof(p)+offset)
            aoff,boff = (offset,0) if order else (0,offset)
            a = initial[aoff:aoff+size]
            b = b''.join((int.from_bytes(a[j*bits//8:(j+1)*bits//8],'little') ^ (((1 << bits)-1)^((j*13)&((1 << bits)-1)))).to_bytes(bits//8,'little') for j in range(n))
            expectedmem = bytearray(initial)
            expectedmem[boff:boff+size] = b
            c = expectedmem[aoff:aoff+size]
            expected = bytes(x^y for x,y in zip(a,c))
            out = outbuf(*([0xa5]*256))
            fn(p,q,out)
            assert bytes(out) == expected+bytes([0xa5])*(256-size),(name,offset)
            assert ctypes.string_at(p,len(initial)) == expectedmem,(name,offset)
