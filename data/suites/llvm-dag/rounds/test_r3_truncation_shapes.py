"""Vector extracts, bitcast/build truncations and narrowing saturated subtract."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def truncation_module():
    defs,cases,decl=[],[],set()
    def add(body,oracle):
        name=f'trunc_shape_{len(cases)}'
        defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out, i32 %index) {{\n{body}\nret void\n}}')
        cases.append((name,oracle))
    def vals(data,bits,n):return [int.from_bytes(data[j*bits//8:(j+1)*bits//8],'little') for j in range(n)]
    def pack(xs,bits):return b''.join((x&((1<<bits)-1)).to_bytes(bits//8,'little') for x in xs)
    for srcbits,n in ((32,4),(64,2),(32,8),(64,4),(32,16),(64,8)):
        t=f'<{n} x i{srcbits}>'
        for dstbits in (8,16,32):
            if dstbits>=srcbits:continue
            for shift in sorted(set((0,dstbits,srcbits-dstbits,3))):
                for index in ('0',str(n-1),'%idx'):
                    for ext in ('sext','zext'):
                        body=f'%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n%v = xor {t} %a, %b\n%idx = and i32 %index, {n-1}\n%x = extractelement {t} %v, i32 {index}\n%s = lshr i{srcbits} %x, {shift}\n%tr = trunc i{srcbits} %s to i{dstbits}\n%r = {ext} i{dstbits} %tr to i64\nstore i64 %r, ptr %out, align 1\n%more = getelementptr i8, ptr %out, i64 64\nstore {t} %v, ptr %more, align 1'
                        def oracle(p,q,j,srcbits=srcbits,dstbits=dstbits,n=n,shift=shift,index=index,ext=ext):
                            v=[x^y for x,y in zip(vals(p,srcbits,n),vals(q,srcbits,n))]
                            idx=(j&(n-1)) if index=='%idx' else int(index)
                            x=(v[idx]>>shift)&((1<<dstbits)-1)
                            if ext=='sext':x=signed(x,dstbits)
                            out=bytearray([0xcc]*256);out[:8]=pack([x],64);out[64:64+n*srcbits//8]=pack(v,srcbits)
                            return out
                        add(body,oracle)
    for bits,n in ((8,16),(16,8),(32,4),(16,16),(32,8)):
        t=f'<{n} x i{bits}>';wide=f'<{n} x i64>'
        for ext in ('sext','zext'):
            for count in (2,n//2):
                for start in (0,n-count):
                    narrow=f'<{count} x i{bits}>';sub=f'<{count} x i64>'
                    mask='<'+', '.join(f'i32 {start+j}' for j in range(count))+'>'
                    body=f'%v = load {t}, ptr %p, align 1\n%e = {ext} {t} %v to {wide}\n%sub = shufflevector {wide} %e, {wide} poison, <{count} x i32> {mask}\n%tr = trunc {sub} %sub to {narrow}\nstore {narrow} %tr, ptr %out, align 1'
                    add(body,lambda p,q,j,bits=bits,count=count,start=start:p[start*bits//8:(start+count)*bits//8]+bytes([0xcc])*(256-count*bits//8))
                    # A sign extension in the extracted wide subvector comes
                    # from truncating an earlier zero extension, then sexting.
                    dst=f'<{count} x i32>'
                    body=f'%v = load {t}, ptr %p, align 1\n%e = zext {t} %v to {wide}\n%sub = shufflevector {wide} %e, {wide} poison, <{count} x i32> {mask}\n%tr = trunc {sub} %sub to {narrow}\n%r = sext {narrow} %tr to {dst}\nstore {dst} %r, ptr %out, align 1' if bits<32 else None
                    if body:add(body,lambda p,q,j,bits=bits,count=count,start=start:pack([signed(x,bits) for x in vals(p,bits,start+count)[start:]],32)+bytes([0xcc])*(256-count*4))
    for bits,n in ((8,16),(16,8),(32,4)):
        # BUILD_VECTOR -> BITCAST -> TRUNCATE, with two packed narrow lanes
        # in each wide lane. Neither neighboring lane is known constant.
        t=f'<{n} x i{bits}>';bc=f'<{n//2} x i{2*bits}>';dst=f'<{n//2} x i{bits}>'
        lines=[];v='poison'
        for j in range(n):
            lines += [f'%p{j} = getelementptr i8, ptr %p, i64 {j*bits//8}',f'%x{j} = load volatile i{bits}, ptr %p{j}, align 1',f'%v{j} = insertelement {t} {v}, i{bits} %x{j}, i32 {j}'];v=f'%v{j}'
        lines += [f'%bc = bitcast {t} {v} to {bc}',f'%tr = trunc {bc} %bc to {dst}',f'store {dst} %tr, ptr %out, align 1']
        add('\n'.join(lines),lambda p,q,j,bits=bits,n=n:pack(vals(p,bits,n)[::2],bits)+bytes([0xcc])*(256-n*bits//16))
    for bits,n in ((8,16),(16,8),(8,32),(16,16)):
        t=f'<{n} x i{bits}>';wide=f'<{n} x i32>';bt=f'<{n} x i1>'
        suffix=f'v{n}i32';decl.add(f'declare {wide} @llvm.usub.sat.{suffix}({wide}, {wide})')
        for rhs in ('wide','narrow','constant'):
            for multiuse in (False,True):
                body=f'%a = load {t}, ptr %p, align 1\n%x = zext {t} %a to {wide}\n'
                if rhs=='wide':body+=f'%y = load {wide}, ptr %q, align 1\n'
                elif rhs=='narrow':body+=f'%b = load {t}, ptr %q, align 1\n%y = zext {t} %b to {wide}\n'
                else:body+=f'%y = add {wide} zeroinitializer, <'+', '.join('i32 127' for _ in range(n))+'>\n'
                body+=f'%sat = call {wide} @llvm.usub.sat.{suffix}({wide} %x, {wide} %y)\n%tr = trunc {wide} %sat to {t}\nstore {t} %tr, ptr %out, align 1'
                if multiuse:body+=f'\n%more = getelementptr i8, ptr %out, i64 128\nstore {wide} %sat, ptr %more, align 1'
                def oracle(p,q,j,bits=bits,n=n,rhs=rhs,multiuse=multiuse):
                    aa=vals(p,bits,n);bb=vals(q,32 if rhs=='wide' else bits,n) if rhs!='constant' else [127]*n
                    result=[max(a-b,0) for a,b in zip(aa,bb)]
                    out=bytearray([0xcc]*256);out[:n*bits//8]=pack(result,bits)
                    if multiuse:out[128:128+n*4]=pack(result,32)
                    return out
                add(body,oracle)
        for pred in ('slt','eq','ult'):
            body=f'%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n%x = zext {t} %a to {wide}\n%y = zext {t} %b to {wide}\n%cond = icmp {pred} {t} %a, %b\n%s = select {bt} %cond, {wide} %x, {wide} %y\n%tr = trunc {wide} %s to {t}\nstore {t} %tr, ptr %out, align 1'
            def oracle(p,q,j,bits=bits,n=n,pred=pred):
                aa=vals(p,bits,n);bb=vals(q,bits,n)
                r=[a if (signed(a,bits)<signed(b,bits) if pred=='slt' else a==b if pred=='eq' else a<b) else b for a,b in zip(aa,bb)]
                return pack(r,bits)+bytes([0xcc])*(256-n*bits//8)
            add(body,oracle)
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_extract_bitcast_and_saturating_truncations(run_cli,tmp_path,options):
    ir,cases=truncation_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    array=ctypes.c_ubyte*256
    for name,oracle in cases:
        fn=getattr(lib,name);fn.argtypes=[ctypes.c_void_p]*3+[ctypes.c_uint32];fn.restype=None
        for seed,index in ((0,0),(173,3)):
            p=bytes((j*19+seed)&255 for j in range(256));q=bytes((j*37+seed+3)&255 for j in range(256))
            pp,qq,out=array(*p),array(*q),array(*([0xcc]*256))
            fn(pp,qq,out,index)
            assert bytes(out)==oracle(p,q,index),(name,index)
            assert bytes(pp)==p,name
            assert bytes(qq)==q,name
