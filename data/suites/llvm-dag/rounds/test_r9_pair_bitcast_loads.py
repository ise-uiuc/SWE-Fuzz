"""Construct wide bitcasts from two independent loads."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,cases = [],[]
    for half,n,t in ((32,2,'double'),(32,2,'<2 x i32>'),(64,2,'<2 x double>'),(64,2,'<4 x i32>'),(64,2,'<2 x i64>')):
        for offset in (0,half//8,half//4):
            for reverse in (False,True):
                for volatile in (False,True):
                    for keep in (False,True):
                        name = f'r9_pairload_{len(cases)}'
                        vol = 'volatile ' if volatile else ''
                        hi,lo = ('%a','%b') if reverse else ('%b','%a')
                        body = [f'%bp = getelementptr i8, ptr %p, i64 {offset}',f'%a = load {vol}i{half}, ptr %p, align 1',f'%b = load {vol}i{half}, ptr %bp, align 1',
                                f'%lo = zext i{half} {lo} to i{2*half}',f'%hi = zext i{half} {hi} to i{2*half}',f'%shift = shl i{2*half} %hi, {half}',f'%bits = or i{2*half} %lo, %shift',
                                f'%r = bitcast i{2*half} %bits to {t}',f'store {t} %r, ptr %out, align 1']
                        if keep:
                            body += [f'store i{half} %a, ptr %extra, align 1']
                        defs.append(f'define void @{name}(ptr %p,ptr %out,ptr %extra) {{\n'+'\n'.join(body)+'\nret void\n}')
                        cases.append((name,half,offset,reverse,keep))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_bitcast_load_pairs(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*128
    p = bytes((j*29+7)&255 for j in range(128))
    for name,half,offset,reverse,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        inp,out,extra = buf(*p),buf(*([0xcc]*128)),buf(*([0xa5]*128))
        fn(inp,out,extra)
        size = half//8
        a,b = p[:size],p[offset:offset+size]
        expected = b+a if reverse else a+b
        assert bytes(out) == expected+bytes([0xcc])*(128-2*size),name
        assert bytes(extra) == (a+bytes([0xa5])*(128-size) if keep else bytes([0xa5])*128),name
        assert bytes(inp) == p,name
