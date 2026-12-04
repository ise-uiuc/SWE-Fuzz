"""Partial reductions preserve lane groups through extension and multiply folds."""
import ctypes
import re
import pytest
from test_r1_scalar import compile_library, signed


def partial_module():
    decl,defs,cases=set(),[],[]
    for bits,n,accn in ((8,16,4),(16,8,4),(8,32,8),(16,16,8),(8,64,16),(16,32,16)):
        t=f'<{n} x i{bits}>'; wide=f'<{n} x i32>'; acc=f'<{accn} x i32>'; bt=f'<{n} x i1>'
        intrinsic=f'llvm.vector.partial.reduce.add.v{accn}i32.v{n}i32'
        decl.add(f'declare {acc} @{intrinsic}({acc}, {wide})')
        def k(v):return '<'+', '.join(f'i32 {v}' for _ in range(n))+'>'
        def add(body,oracle):
            name=f'partial_{len(cases)}'
            prefix=f'%a = load {t}, ptr %pa, align 1\n%b = load {t}, ptr %pb, align 1\n%acc = load {acc}, ptr %pc, align 1'
            defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{prefix}\n{body}\n%r = call {acc} @{intrinsic}({acc} %acc, {wide} %input)\nstore {acc} %r, ptr %out, align 1\nret void\n}}')
            cases.append((name,bits,n,accn,oracle))
        for ext in ('sext','zext'):
            ex=lambda x,ext=ext,bits=bits:signed(x,bits) if ext=='sext' else x
            for neg in (False,True):
                for masked in (False,True):
                    body=f'%e = {ext} {t} %a to {wide}\n'
                    value='%e'
                    if neg:body+=f'%neg = sub {wide} zeroinitializer, %e\n';value='%neg'
                    if masked:body+=f'%p = icmp slt {t} %b, zeroinitializer\n%input = select {bt} %p, {wide} {value}, {wide} zeroinitializer'
                    else:body+=f'%input = add {wide} {value}, zeroinitializer'
                    add(body,lambda a,b,ex=ex,neg=neg,masked=masked,bits=bits:(-1 if neg else 1)*ex(a) if not masked or signed(b,bits)<0 else 0)
            for ext2 in ('sext','zext'):
                ey=lambda x,ext2=ext2,bits=bits:signed(x,bits) if ext2=='sext' else x
                for neg in (False,True):
                    for masked in (False,True):
                        body=f'%x = {ext} {t} %a to {wide}\n%y = {ext2} {t} %b to {wide}\n%mul = mul {wide} %x, %y\n'
                        value='%mul'
                        if neg:body+=f'%neg = sub {wide} zeroinitializer, %mul\n';value='%neg'
                        if masked:body+=f'%p = icmp slt {t} %b, zeroinitializer\n%input = select {bt} %p, {wide} {value}, {wide} zeroinitializer'
                        else:body+=f'%input = add {wide} {value}, zeroinitializer'
                        add(body,lambda a,b,ex=ex,ey=ey,neg=neg,masked=masked,bits=bits:(-1 if neg else 1)*ex(a)*ey(b) if not masked or signed(b,bits)<0 else 0)
            for constant in (3,-3,127,255,256,65535):
                body=f'%x = {ext} {t} %a to {wide}\n%input = mul {wide} %x, {k(constant)}'
                add(body,lambda a,b,ex=ex,constant=constant:ex(a)*constant)
            for shift in (1,7,8):
                body=f'%x = {ext} {t} %a to {wide}\n%input = shl {wide} %x, {k(shift)}'
                add(body,lambda a,b,ex=ex,shift=shift:ex(a)<<shift)
        # An unextended operand, a nonconstant shift, and nonzero select false
        # arms deliberately fail early matching tests without losing semantics.
        body=f'%x = zext {t} %a to {wide}\n%y = zext {t} %b to {wide}\n%shift = and {wide} %y, {k(3)}\n%input = shl {wide} %x, %shift'
        add(body,lambda a,b:a<<(b&3))
        body=f'%x = zext {t} %a to {wide}\n%p = icmp slt {t} %b, zeroinitializer\n%input = select {bt} %p, {wide} %x, {wide} {k(7)}'
        add(body,lambda a,b,bits=bits:a if signed(b,bits)<0 else 7)
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_partial_reduction_lane_layout_and_integer_folds(run_cli,tmp_path,options):
    ir,cases=partial_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,accn,oracle in cases:
        array={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}[bits]*n
        acct=ctypes.c_uint32*accn
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*4; fn.restype=None
        mask=(1<<bits)-1
        for seed in (0,127,255):
            aa=[((j*71 if accn==4 else 0)+seed)&mask for j in range(n)];bb=[((j*133 if accn==4 else 0)+seed+1)&mask for j in range(n)]
            cc=[(j*0x12345679+seed)&0xffffffff for j in range(accn)]
            a,b,c,out=array(*aa),array(*bb),acct(*cc),acct()
            fn(a,b,c,out)
            expected=[(cc[j]+sum(oracle(aa[i],bb[i]) for i in range(j,n,accn)))&0xffffffff for j in range(accn)]
            assert list(out)==expected,(name,bits,seed)


@pytest.mark.parametrize('attrs',['+avx512vnni','+avx512vnni,+avxvnniint8,+avxvnniint16'])
def test_partial_reduction_dot_product_legality(run_cli,tmp_path,attrs):
    ir,cases=partial_module()
    # A fixed signed i16 product shape maps to one dot-product instruction.
    ir+='''
declare <4 x i32> @llvm.vector.partial.reduce.add.v4i32.v8i32(<4 x i32>, <8 x i32>)
define void @signed_dot(ptr %p, ptr %q, ptr %out) {
 %a = load <8 x i16>, ptr %p, align 1
 %b = load <8 x i16>, ptr %q, align 1
 %x = sext <8 x i16> %a to <8 x i32>
 %y = sext <8 x i16> %b to <8 x i32>
 %mul = mul <8 x i32> %x, %y
 %r = call <4 x i32> @llvm.vector.partial.reduce.add.v4i32.v8i32(<4 x i32> zeroinitializer, <8 x i32> %mul)
 store <4 x i32> %r, ptr %out, align 1
 ret void
}
'''
    # The declaration already exists in the generated module.
    ir=ir.replace('\ndeclare <4 x i32> @llvm.vector.partial.reduce.add.v4i32.v8i32(<4 x i32>, <8 x i32>)\ndefine void @signed_dot', '\ndefine void @signed_dot')
    src=tmp_path/'partial.ll';asm=tmp_path/'partial.s';src.write_text(ir)
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-O2','-disable-cgp','-mcpu=skylake-avx512',f'-mattr={attrs}',str(src),'-o',str(asm),timeout=90)
    assert result.exit_code==0,result.stderr
    text=asm.read_text()
    for name,*_ in cases:
        assert f'\t.type\t{name},@function' in text,name
        assert '\tretq' in text.split(name+':',1)[1].split('.Lfunc_end',1)[0],name
    body=text.split('signed_dot:',1)[1].split('.Lfunc_end',1)[0]
    assert len(re.findall(r'\bvpdpwssd\b',body))==1,body
