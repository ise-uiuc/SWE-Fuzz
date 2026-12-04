"""Truncation and sign extension distributed over vector extraction."""
import ctypes
import pytest
from test_r1_scalar import compile_library,signed


def module():
    defs,cases = [],[]
    for small,wide in ((8,32),(16,32),(8,64),(16,64),(32,64)):
        for n in (2,4,8):
            for ext in ('zext','sext'):
                for offset in (0,n,n//2):
                    for result in ('trunc','sign'):
                        name = f'r7_vcast_{len(cases)}'
                        st,wt,half = f'<{2*n} x i{small}>',f'<{2*n} x i{wide}>',f'<{n} x i{wide}>'
                        nt = f'<{n} x i{small}>'
                        mask = '<'+', '.join(f'i32 {i+offset}' for i in range(n))+'>'
                        body = [f'%src = load {st}, ptr %p, align 1',f'%ext = {ext} {st} %src to {wt}',f'%extract = shufflevector {wt} %ext, {wt} poison, <{n} x i32> {mask}',f'%trunc = trunc {half} %extract to {nt}']
                        vt,val = nt,'%trunc'
                        if result == 'sign':
                            body += [f'%r = sext {nt} %trunc to {half}']
                            vt,val = half,'%r'
                        body += [f'store {vt} {val}, ptr %out, align 1','ret void']
                        defs += [f'define void @{name}(ptr %p, ptr %out) {{\n'+'\n'.join(body)+'\n}']
                        cases.append((name,small,wide,n,offset,result))
    for small,n,factor in ((8,8,2),(16,4,2),(32,2,2),(16,4,4),(32,4,2)):
        wide = small*factor
        name = f'r7_vcast_{len(cases)}'
        st,wt,nt = f'<{n*factor} x i{small}>',f'<{n} x i{wide}>',f'<{n} x i{small}>'
        body = []
        for i in range(n*factor):
            body += [f'%p{i} = getelementptr i{small}, ptr %p, i32 {i}',f'%x{i} = load i{small}, ptr %p{i}, align 1',f'%v{i} = insertelement {st} '+('poison' if i==0 else f'%v{i-1}')+f', i{small} %x{i}, i32 {i}']
        body += [f'%cast = bitcast {st} %v{n*factor-1} to {wt}',f'%r = trunc {wt} %cast to {nt}',f'store {nt} %r, ptr %out, align 1','ret void']
        defs += [f'define void @{name}(ptr %p, ptr %out) {{\n'+'\n'.join(body)+'\n}']
        cases.append((name,small,wide,n,factor,'build'))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_vector_casts_across_extraction(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,small,wide,n,offset,result in cases:
        sty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}[small]
        obits = wide if result=='sign' else small
        oty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[obits]
        count = n*offset if result=='build' else 2*n
        vv = [(0x81ABCDE0+i*919)&((1<<small)-1) for i in range(count)]
        inp,out = (sty*count)(*vv),(oty*(n+1))(*([83]*(n+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        fn(inp,out)
        expected = vv[::offset] if result=='build' else vv[offset:offset+n]
        if result=='sign':
            expected = [signed(v,small)&((1<<wide)-1) for v in expected]
        assert list(out) == expected+[83],name
