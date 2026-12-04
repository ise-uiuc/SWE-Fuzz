"""Consecutive load insertion and store forwarding between memory types."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def memory_vector_module():
    defs,cases=[],[]
    def add(body,written,loaded,oracle):
        name=f'memvec{len(cases)}'
        defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}')
        cases.append((name,written,loaded,oracle))
    for bits in (8,16,32,64):
        for n in (2,4,8):
            size=bits//8; t=f'<{n} x i{bits}>'
            for side in ('first','last'):
                for destbits in sorted(set((bits,32,64))):
                    if destbits<bits: continue
                    for ext in ('sext','zext') if destbits>bits else ('',):
                        for volatile in ('','volatile '):
                            vt=f'<{n} x i{destbits}>'
                            voff,soff=(size,0) if side=='first' else (0,n*size)
                            idx=0 if side=='first' else n-1
                            mask=[-1]+list(range(n-1)) if side=='first' else list(range(1,n))+[-1]
                            prefix=f'%vp = getelementptr i8, ptr %p, i64 {voff}\n%sp = getelementptr i8, ptr %p, i64 {soff}\n%vraw = load {volatile}{t}, ptr %vp, align 1\n%sraw = load {volatile}i{bits}, ptr %sp, align 1\n'
                            if ext:
                                prefix+=f'%v = {ext} {t} %vraw to {vt}\n%s = {ext} i{bits} %sraw to i{destbits}\n'
                            else:
                                prefix+=f'%v = add {t} %vraw, zeroinitializer\n%s = add i{bits} %sraw, 0\n'
                            body=prefix+f'%sh = shufflevector {vt} %v, {vt} poison, <{n} x i32> <'+', '.join('i32 poison' if j<0 else f'i32 {j}' for j in mask)+f'>\n%r = insertelement {vt} %sh, i{destbits} %s, i32 {idx}\nstore {vt} %r, ptr %out, align 1'
                            def oracle(p,q,side=side,bits=bits,destbits=destbits,n=n,ext=ext):
                                start=0 if side=='first' else bits//8
                                vals=[int.from_bytes(p[start+j*bits//8:start+(j+1)*bits//8],'little') for j in range(n)]
                                if ext=='sext': vals=[signed(x,bits)&((1<<destbits)-1) for x in vals]
                                return b''.join(x.to_bytes(destbits//8,'little') for x in vals)
                            add(body,0,n*destbits//8,oracle)
    # Store a larger type then reload a scalar, vector, or floating type from
    # the same address. This tests forwarding, bitcasts and truncating loads.
    types=[('i16',2),('i32',4),('float',4),('i64',8),('double',8),('<4 x i8>',4),('<2 x i16>',4),('<4 x i32>',16),('<2 x i64>',16),('<8 x i32>',32)]
    for st,ss in types:
        for lt,ls in types:
            if ls>ss: continue
            for offset in sorted(set((0,ss-ls))):
                body=f'%src = load {st}, ptr %q, align 1\nstore {st} %src, ptr %p, align 1\n%lp = getelementptr i8, ptr %p, i64 {offset}\n%v = load {lt}, ptr %lp, align 1\nstore {lt} %v, ptr %out, align 1'
                add(body,ss,ls,lambda p,q,offset=offset,ls=ls:q[offset:offset+ls])
                if lt.startswith('i') and int(lt[1:])<64:
                    for ext in ('zext','sext'):
                        bits=int(lt[1:])
                        body=f'%src = load {st}, ptr %q, align 1\nstore {st} %src, ptr %p, align 1\n%lp = getelementptr i8, ptr %p, i64 {offset}\n%v = load {lt}, ptr %lp, align 1\n%r = {ext} {lt} %v to i64\nstore i64 %r, ptr %out, align 1'
                        def oracle(p,q,offset=offset,ls=ls,ext=ext,bits=bits):
                            value=int.from_bytes(q[offset:offset+ls],'little')
                            if ext=='sext': value=signed(value,bits)
                            return (value&((1<<64)-1)).to_bytes(8,'little')
                        add(body,ss,8,oracle)
    # Extensions of selects between two compatible loads.
    for bits in (8,16,32):
        for n in (1,4,8):
            t=f'i{bits}' if n==1 else f'<{n} x i{bits}>'
            wide='i64' if n==1 else f'<{n} x i64>'
            bt='i1' if n==1 else f'<{n} x i1>'
            zero='0' if n==1 else 'zeroinitializer'
            for ext in ('sext','zext'):
                body=f'%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n%c = icmp slt {t} %a, {zero}\n%sel = select {bt} %c, {t} %a, {t} %b\n%r = {ext} {t} %sel to {wide}\nstore {wide} %r, ptr %out, align 1'
                def oracle(p,q,bits=bits,n=n,ext=ext):
                    vals=[]
                    for j in range(n):
                        a=int.from_bytes(p[j*bits//8:(j+1)*bits//8],'little'); b=int.from_bytes(q[j*bits//8:(j+1)*bits//8],'little')
                        x=a if signed(a,bits)<0 else b
                        if ext=='sext': x=signed(x,bits)
                        vals.append((x&((1<<64)-1)).to_bytes(8,'little'))
                    return b''.join(vals)
                add(body,0,n*8,oracle)
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[("-O2",),("-O3","-mcpu=haswell","-combiner-global-alias-analysis","-combiner-topological-sorting=true")])
def test_memory_vector_insertion_and_cross_type_forwarding(run_cli,tmp_path,options):
    ir,cases=memory_vector_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    array=ctypes.c_ubyte*256
    for name,written,loaded,oracle in cases:
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*3; fn.restype=None
        for seed in (0,173):
            p=bytes((j*29+seed)&255 for j in range(256)); q=bytes((j*17+seed+7)&255 for j in range(256))
            pp,qq,out=array(*p),array(*q),array(*([0xcc]*256))
            fn(pp,qq,out)
            assert bytes(out)==oracle(p,q)+bytes([0xcc])*(256-loaded),name
            assert bytes(pp)==q[:written]+p[written:],name
            assert bytes(qq)==q,name
