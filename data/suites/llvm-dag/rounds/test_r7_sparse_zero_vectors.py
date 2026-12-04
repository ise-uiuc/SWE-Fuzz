"""Zero-extension absorbed by a vector with only its first lane populated."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    defs,cases = [],[]
    for bits,n in ((16,8),(32,4),(32,8),(64,2),(64,4)):
        for small in (1,7,8,9,16,17,24,32):
            if small >= bits:
                continue
            for style in ('first','second','constant','two','signed'):
                t,vt = f'i{bits}',f'<{n} x i{bits}>'
                name = f'r7_sparse_{len(cases)}'
                body = [f'%v = trunc i64 %x to i{small}',f'%ext = '+('sext' if style=='signed' else 'zext')+f' i{small} %v to {t}']
                lane = 1 if style=='second' else 0
                body += [f'%vec = insertelement {vt} zeroinitializer, {t} %ext, i32 {lane}']
                val = '%vec'
                if style in ('constant','two'):
                    body += [f'%vec2 = insertelement {vt} %vec, {t} '+('1' if style=='constant' else '%ext')+', i32 1']
                    val = '%vec2'
                body += [f'store {vt} {val}, ptr %out, align 1','ret void']
                defs += [f'define void @{name}(i64 %x, ptr %out) {{\n'+'\n'.join(body)+'\n}']
                cases.append((name,bits,n,small,style))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_zero_filled_vectors(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,small,style in cases:
        ty = {16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_uint64,ctypes.c_void_p],None
        for x in (0,1,0xFFFFFFFFFFFFFFFF,0x9741826ABCDEF058):
            v = x&((1<<small)-1)
            if style=='signed' and v>>(small-1):
                v = (v-(1<<small))&((1<<bits)-1)
            expected = [0]*n
            expected[1 if style=='second' else 0] = v
            if style in ('constant','two'):
                expected[1] = 1 if style=='constant' else v
            out = (ty*(n+1))(*([71]*(n+1)))
            fn(x,out)
            assert list(out) == expected+[71], (name,x)
