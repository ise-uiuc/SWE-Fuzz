"""Bfloat loads and vector lanes widened to IEEE single/double precision."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    defs,cases = [],[]
    for n in (1,2,4,8,16):
        for dest in ('float','double'):
            st = 'bfloat' if n==1 else f'<{n} x bfloat>'
            it = 'i16' if n==1 else f'<{n} x i16>'
            wt = dest if n==1 else f'<{n} x {dest}>'
            for mode in ('load','freeze','bits','select'):
                name = f'r11_bfloat_{len(cases)}'
                if mode=='bits':
                    body = [f'%bits = load {it},ptr %p,align 1',f'%a = bitcast {it} %bits to {st}']
                else:body = [f'%a = load {st},ptr %p,align 1']
                a = '%a'
                if mode=='freeze':
                    body += [f'%fr = freeze {st} %a']
                    a = '%fr'
                elif mode=='negative':
                    body += [f'%neg = fneg {st} %a']
                    a = '%neg'
                body += [f'%x = fpext {st} {a} to {wt}']
                if mode=='select':
                    bt = 'i1' if n==1 else f'<{n} x i1>'
                    body += [f'%b = load {st},ptr %q,align 1',f'%y = fpext {st} %b to {wt}',f'%cmp = fcmp olt {wt} %x,%y',f'%xp = fadd {wt} %x, '+('0.25' if n==1 else '<'+', '.join(f'{dest} 0.25' for _ in range(n))+'>'),f'%yp = fadd {wt} %y, '+('1.0' if n==1 else '<'+', '.join(f'{dest} 1.0' for _ in range(n))+'>'),f'%r = select {bt} %cmp,{wt} %xp,{wt} %yp']
                else:body += [f'%r = fadd {wt} %x, '+ ('-0.0' if n==1 else '<'+', '.join(f'{dest} -0.0' for _ in range(n))+'>')]
                body += [f'store {wt} %r,ptr %out,align 1']
                defs.append(f'define void @{name}(ptr %p,ptr %q,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                cases.append((name,n,dest,mode))
    # Supply the standard conversion libcall so the test does not depend on
    # the host compiler runtime having bfloat support. The finite values used
    # here use round-to-nearest, ties-to-even.
    defs.append("""define bfloat @__truncsfbf2(float %f) {
%bits = bitcast float %f to i32
%upper = lshr i32 %bits, 16
%lsb = and i32 %upper, 1
%bias = add i32 %lsb, 32767
%rounded = add i32 %bits, %bias
%word = lshr i32 %rounded, 16
%small = trunc i32 %word to i16
%r = bitcast i16 %small to bfloat
ret bfloat %r
}""")
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_bfloat_extension_and_lane_selects(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*256
    for name,n,dest,mode in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fmt = 'f' if dest=='float' else 'd'
        for sign in (0,0x8000):
            aa = [((0x3e80+j*33)^sign) for j in range(n)]
            bb = [(0x4080-j*17)^sign for j in range(n)]
            value = lambda x:struct.unpack('<f',struct.pack('<I',x << 16))[0]
            pack = lambda xs:b''.join(x.to_bytes(2,'little') for x in xs)
            out = buf(*([0xa5]*256))
            fn(buf(*pack(aa)),buf(*pack(bb)),out)
            values = [(value(a)+0.25 if value(a)<value(b) else value(b)+1.0) if mode=='select' else -value(a) if mode=='negative' else value(a) for a,b in zip(aa,bb)]
            expected = struct.pack('<'+fmt*n,*values)
            assert bytes(out) == expected+bytes([0xa5])*(256-len(expected)),(name,sign)


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_bfloat_roundtrip_contraction_guards(run_cli,tmp_path,cpu):
    support,_ = module()
    defs,cases = [],[]
    for n in (1,2,4,8):
        ft = 'float' if n==1 else f'<{n} x float>'
        bt = 'bfloat' if n==1 else f'<{n} x bfloat>'
        for nf in ('','contract ','nnan ninf contract '):
            for wf in ('','nnan contract ','ninf contract ','nnan ninf contract '):
                for keep in (False,True):
                    name = f'r11_bfround_{len(cases)}'
                    body = [f'%x = load {ft},ptr %p,align 1',f'%n = fptrunc {nf}{ft} %x to {bt}',f'%r = fpext {wf}{bt} %n to {ft}',f'store {ft} %r,ptr %out,align 1']
                    if keep:body += [f'%ep = getelementptr i8,ptr %out,i64 64',f'store {bt} %n,ptr %ep,align 1']
                    defs.append(f'define void @{name}(ptr %p,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                    cases.append((name,n,nf,wf,keep))
    lib = compile_library(run_cli,tmp_path,support+'\n'+'\n'.join(defs),'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*128
    for name,n,nf,wf,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        inputs = [[2.0+j/4 for j in range(n)],[-4.0+j/8 for j in range(n)]]
        # Without a permission to remove the rounding step, also check ties
        # and adjacent values in the discarded low sixteen mantissa bits.
        if not nf or not wf:inputs += [[1.0+2**-8+j*2**-16 for j in range(n)]]
        for values in inputs:
            data = struct.pack('<'+'f'*n,*values)
            words = struct.unpack('<'+'I'*n,data)
            rounded = [((x+32767+((x >> 16)&1)) >> 16)&65535 for x in words]
            expected = b''.join((x << 16).to_bytes(4,'little') for x in rounded)
            out = buf(*([0xa5]*128))
            fn(buf(*data),out)
            assert bytes(out)[:4*n] == expected,(name,values)
            tail = bytearray([0xa5]*(128-4*n))
            if keep:tail[64-4*n:64-4*n+2*n] = b''.join(x.to_bytes(2,'little') for x in rounded)
            assert bytes(out)[4*n:] == tail,(name,values)
