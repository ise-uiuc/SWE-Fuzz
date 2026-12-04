"""Extension and sign-in-register folds around masked memory operations."""
import ctypes
import pytest
from test_r1_scalar import compile_library,signed


def module():
    defs,decls,cases = [],set(),[]
    for small,big,n in ((8,32,4),(16,32,4),(8,64,4),(16,64,4),(32,64,4),(16,32,8)):
        st,vt,mt = f'<{n} x i{small}>',f'<{n} x i{big}>',f'<{n} x i1>'
        for kind in ('load','expandload','gather'):
            for style in ('direct','roundtrip','freeze','extra','freezeextra'):
                name = f'r7_maskext_{len(cases)}'
                body = [f'%cv = load <{n} x i32>, ptr %control, align 1',f'%mask = icmp slt <{n} x i32> %cv, zeroinitializer',f'%pass = load {st}, ptr %base, align 1']
                if kind == 'gather':
                    pt = f'<{n} x ptr>'
                    decls.add(f'declare {st} @llvm.masked.gather.v{n}i{small}.v{n}p0({pt}, {mt}, {st})')
                    body += [f'%pv = insertelement {pt} poison, ptr %p, i32 0',f'%ps = shufflevector {pt} %pv, {pt} poison, <{n} x i32> zeroinitializer',f'%ptrs = getelementptr i{small}, {pt} %ps, <{n} x i64> <'+', '.join(f'i64 {i*2}' for i in range(n))+'>',f'%ld = call {st} @llvm.masked.gather.v{n}i{small}.v{n}p0({pt} %ptrs, {mt} %mask, {st} %pass)']
                else:
                    decls.add(f'declare {st} @llvm.masked.{kind}.v{n}i{small}.p0(ptr, {mt}, {st})')
                    body += [f'%ld = call {st} @llvm.masked.{kind}.v{n}i{small}.p0(ptr %p, {mt} %mask, {st} %pass)']
                if style == 'direct':
                    body += [f'%r = sext {st} %ld to {vt}']
                else:
                    body += [f'%z = zext {st} %ld to {vt}']
                    v = '%z'
                    if style in ('freeze','freezeextra'):
                        body += [f'%f = freeze {vt} %z']
                        v = '%f'
                    body += [f'%tr = trunc {vt} {v} to {st}',f'%r = sext {st} %tr to {vt}']
                    if style in ('extra','freezeextra'):
                        body += [f'store {vt} {v}, ptr %extra, align 1']
                body += [f'store {vt} %r, ptr %out, align 1','ret void']
                defs += [f'define void @{name}(ptr %p, ptr %base, ptr %control, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\n}']
                cases.append((name,small,big,n,kind,style))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell'),('-O2','-disable-cgp','-mcpu=znver3')])
def test_masked_load_extension_chains(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,small,big,n,kind,style in cases:
        sty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}[small]
        bty = ctypes.c_uint32 if big == 32 else ctypes.c_uint64
        values = [(0x97AB32F1+i*391)&((1<<small)-1) for i in range(2*n)]
        base = [((1<<(small-1))+i*5)&((1<<small)-1) for i in range(n)]
        a,b = (sty*(2*n))(*values),(sty*n)(*base)
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        for controls in ([1]*n,[-1]*n,[-1 if i%2 else 1 for i in range(n)]):
            c = (ctypes.c_int32*n)(*controls)
            out,extra = (bty*(n+1))(*([63]*(n+1))),(bty*(n+1))(*([81]*(n+1)))
            fn(a,b,c,out,extra)
            selected,k = [],0
            for i in range(n):
                index = 2*i if kind == 'gather' else k if kind == 'expandload' else i
                selected.append(values[index] if controls[i]<0 else base[i])
                k += int(controls[i]<0)
            expected = [signed(v,small)&((1<<big)-1) for v in selected]
            assert list(out) == expected+[63], (name,controls)
            assert list(extra) == (selected if style in ('extra','freezeextra') else [81]*n)+[81], (name,controls)
