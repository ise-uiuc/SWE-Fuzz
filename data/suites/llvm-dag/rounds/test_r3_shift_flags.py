"""Exact-shift cancellations and sign extension of wrapped bit fields."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def shift_flag_module():
    defs,cases=[],[]
    def add(bits,n,body,oracle):
        t=f'i{bits}' if n==1 else f'<{n} x i{bits}>'
        name=f'shift_flag_{len(cases)}'
        defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n{body}\nstore {t} %r, ptr %out, align 1\nret void\n}}')
        cases.append((name,bits,n,oracle))
    for bits,n in ((8,1),(16,1),(32,1),(64,1),(8,16),(16,8),(32,4),(16,16),(32,8),(64,2)):
        t=f'i{bits}' if n==1 else f'<{n} x i{bits}>'
        mask=(1<<bits)-1
        def k(v,b=bits):return str(v) if n==1 else '<'+', '.join(f'i{b} {v}' for _ in range(n))+'>'
        for right in ('lshr','ashr'):
            for inner in (1,3):
                for outer in (1,3,5):
                    body=f'%x = {right} exact {t} %a, {k(inner)}\n%r = shl {t} %x, {k(outer)}'
                    add(bits,n,body,lambda a,b,right=right,inner=inner,outer=outer,bits=bits:(signed(a,bits)>>inner if right=='ashr' else a>>inner)<<outer)
        for narrow in (8,16,32):
            if narrow>=bits:continue
            shift=bits-narrow
            for op in ('add','sub'):
                for lowbits in (False,True):
                    constant=(3<<shift)|(7 if lowbits else 0)
                    body=f'%x = shl {t} %a, {k(shift)}\n%y = {op} {t} '+(f'%x, {k(constant)}' if op=='add' else f'{k(constant)}, %x')+f'\n%r = ashr {t} %y, {k(shift)}'
                    add(bits,n,body,lambda a,b,op=op,shift=shift,c=constant,bits=bits:signed(((a<<shift)+c if op=='add' else c-(a<<shift)),bits)>>shift)
            for shr in ('lshr','ashr'):
                nt=f'i{narrow}' if n==1 else f'<{n} x i{narrow}>'
                body=f'%x = {shr} {t} %a, {k(shift)}\n%tr = trunc {t} %x to {nt}\n%s = ashr {nt} %tr, {k(1,narrow)}\n%r = sext {nt} %s to {t}'
                add(bits,n,body,lambda a,b,bits=bits,narrow=narrow,shift=shift,shr=shr:signed((signed(a,bits)>>shift if shr=='ashr' else a>>shift),narrow)>>1)
        for shift in (1,3):
            for constant in (8,16,24):
                # Shrinking %a gives enough signed headroom for add nsw,
                # even for i8. These values never make poison at runtime.
                body=f'%safe = ashr {t} %a, {k(3)}\n%x = add nsw {t} %safe, {k(constant)}\n%r = ashr {t} %x, {k(shift)}'
                add(bits,n,body,lambda a,b,shift=shift,c=constant,bits=bits:(signed(a,bits)//8+c)>>shift)
        if bits<64:
            wt=f'i{bits*2}' if n==1 else f'<{n} x i{bits*2}>'
            for shift in (1,3):
                body=f'%safe = ashr {t} %a, {k(3)}\n%x = add nsw {t} %safe, {k(7)}\n%e = sext {t} %x to {wt}\n%s = shl {wt} %e, {k(shift,bits*2)}\n%r = trunc {wt} %s to {t}'
                add(bits,n,body,lambda a,b,shift=shift,bits=bits:(signed(a,bits)//8+7)<<shift)
        # Arithmetic shifts around a NOT merge with saturation at width-1.
        for c1,c2 in ((1,3),(bits-1,3)):
            body=f'%x = ashr {t} %a, {k(c1)}\n%not = xor {t} %x, {k(-1)}\n%r = ashr {t} %not, {k(c2)}'
            add(bits,n,body,lambda a,b,c1=c1,c2=c2,bits=bits:~(signed(a,bits)>>c1)>>c2)
        # After legalization, shifted truncation of a vector extract should
        # narrow the extract itself instead of scalarizing a vector binop.
        if n>1 and bits>=32:
            for dst in (8,16):
                for shift in (dst,3):
                    body=f'%a = load volatile {t}, ptr %p, align 1\n%x = extractelement {t} %a, i32 {n-1}\n%s = lshr i{bits} %x, {shift}\n%tr = trunc i{bits} %s to i{dst}\n%r = zext i{dst} %tr to i64\nstore i64 %r, ptr %out, align 1'
                    name=f'volatile_extract_{len(cases)}'
                    defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}')
                    cases.append((name,bits,n,('extract',dst,shift)))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell','-disable-vector-combine')])
def test_exact_and_nsw_shifts_and_extracts(run_cli,tmp_path,options):
    ir,cases=shift_flag_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,oracle in cases:
        ty={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        array=ty*n;mask=(1<<bits)-1
        fn=getattr(lib,name);fn.argtypes=[ctypes.c_void_p]*3;fn.restype=None
        for seed in (0,1<<(bits-1),mask-7):
            # All input elements have three zero low bits for the exact
            # right shifts. The remaining bits still vary across vector lanes.
            aa=[(seed+j*72)&mask&~7 for j in range(n)]
            bb=[(seed+j*136)&mask for j in range(n)]
            a,b,out=array(*aa),array(*bb),(ctypes.c_ubyte*256)(*([0xcc]*256))
            fn(a,b,out)
            if isinstance(oracle,tuple):
                _,dst,shift=oracle;expected=((aa[-1]>>shift)&((1<<dst)-1)).to_bytes(8,'little')
            else:expected=b''.join((oracle(x,y)&mask).to_bytes(bits//8,'little') for x,y in zip(aa,bb))
            assert bytes(out)==expected+bytes([0xcc])*(256-len(expected)),(name,seed)
