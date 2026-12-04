"""Reversed copy pairs, nonconsecutive copies, load slices and narrow updates."""
import ctypes
import pytest
from test_r1_scalar import compile_library
from test_r2_memory_chains import aligned_bytes


def memory_shapes_module():
    defs,cases=[],[]
    def add(body,oracle,attributes=' noalias'):
        name=f'memory_shape_{len(cases)}'
        defs.append(f'define void @{name}(ptr{attributes} %p, ptr{attributes} %q, ptr{attributes} %out) {{\n{body}\nret void\n}}')
        cases.append((name,oracle))
    for t,size in (('i8',1),('i16',2),('i32',4),('i64',8),('<4 x i32>',16),('<2 x i64>',16)):
        for count in (2,3,5,8):
            for order in ('forward','reverse','pairs','holes','bases'):
                indexes=list(range(count))
                if order=='reverse': indexes.reverse()
                elif order=='pairs': indexes=[j^1 if (j^1)<count else j for j in indexes]
                elif order=='holes': indexes=[j*2 for j in indexes]
                for nt in (False,True):
                    lines=[]
                    for j,src in enumerate(indexes):
                        base='%out' if order=='bases' and j==count-1 else '%p'
                        md=', !nontemporal !0' if nt else ''
                        lines += [f'%src{j} = getelementptr i8, ptr {base}, i64 {src*size}',f'%x{j} = load {t}, ptr %src{j}, align {size}{md}']
                    for j in range(count):
                        lines += [f'%dst{j} = getelementptr i8, ptr %q, i64 {j*size}',f'store {t} %x{j}, ptr %dst{j}, align {size}{md}']
                    def copy(p,q,out,indexes=indexes,size=size,order=order):
                        for j,src in enumerate(indexes):
                            data=out if order=='bases' and j==len(indexes)-1 else p
                            q[j*size:(j+1)*size]=data[src*size:(src+1)*size]
                    add('\n'.join(lines),copy)
    # Different load chains and stores between loads retain dependencies.
    for bits in (16,32,64):
        size=bits//8
        for call in (False,True):
            for reverse in (False,True):
                a,b=(size,0) if reverse else (0,size)
                lines=[f'%a = getelementptr i8, ptr %p, i64 {a}',f'%b = getelementptr i8, ptr %p, i64 {b}',f'%v = load i{bits}, ptr %a, align {size}']
                if call: lines.append('call void @touch(ptr %p)')
                else: lines.append('store volatile i8 77, ptr %p, align 1')
                lines += [f'%w = load i{bits}, ptr %b, align {size}',f'%d = getelementptr i8, ptr %q, i64 {size}',f'store i{bits} %v, ptr %q, align {size}',f'store i{bits} %w, ptr %d, align {size}']
                def chained(p,q,out,a=a,b=b,size=size):
                    first=p[a:a+size]; p[0]=77
                    q[:size]=first; q[size:2*size]=p[b:b+size]
                add('\n'.join(lines),chained)
    for parts in (((0,32),(32,32)),((0,8),(56,8)),((0,16),(16,16),(32,16),(48,16)),((8,8),(24,16),(56,8)),((0,16),(8,16)),((3,8),(32,16)),((0,3),(16,12))):
        for extend in ('zext','sext'):
            lines=['%loaded = load i64, ptr %p, align 8']
            for j,(shift,width) in enumerate(parts):
                lines += [f'%s{j} = lshr i64 %loaded, {shift}',f'%t{j} = trunc i64 %s{j} to i{width}',f'%e{j} = {extend} i{width} %t{j} to i64',f'%d{j} = getelementptr i8, ptr %out, i64 {j*8}',f'store i64 %e{j}, ptr %d{j}, align 8']
            def slice_load(p,q,out,parts=parts,extend=extend):
                value=int.from_bytes(p[:8],'little')
                for j,(shift,width) in enumerate(parts):
                    x=(value>>shift)&((1<<width)-1)
                    if extend=='sext' and x>>(width-1):x-=1<<width
                    out[j*8:(j+1)*8]=(x&((1<<64)-1)).to_bytes(8,'little')
            add('\n'.join(lines),slice_load)
    for bits in (16,32,64):
        mask=(1<<bits)-1; size=bits//8
        for shift in range(0,bits,8):
            for bytewidth in (1,2,3):
                if shift+8*bytewidth>bits:continue
                changed=((1<<(bytewidth*8))-1)<<shift
                for op in ('and','or','xor'):
                    imm=mask^changed if op=='and' else changed
                    body=f'%v = load i{bits}, ptr %p, align {size}\n%x = {op} i{bits} %v, {imm}\nstore i{bits} %x, ptr %p, align {size}'
                    def update(p,q,out,op=op,imm=imm,size=size):
                        x=int.from_bytes(p[:size],'little')
                        x=x&imm if op=='and' else x|imm if op=='or' else x^imm
                        p[:size]=x.to_bytes(size,'little')
                    add(body,update)
    return '!0 = !{i32 1}\ndefine void @touch(ptr %p) noinline optnone { store volatile i8 77, ptr %p, align 1\nret void\n}\n'+'\n'.join(defs),cases


@pytest.mark.parametrize('options',[
    ('-O2','-disable-cgp','-combiner-stress-load-slicing','-combiner-reduce-load-op-store-width-force-narrowing-profitable'),
    ('-O3','-disable-cgp','-mcpu=haswell','-combiner-store-merge-dependence-limit=1'),
    ('-O2','-disable-cgp','-combiner-store-merging=false','-combiner-shrink-load-replace-store-with-store=false','-combiner-reduce-load-op-store-width=false','-combiner-tokenfactor-inline-limit=2'),
])
def test_copy_orders_slices_and_load_modify_store(run_cli,tmp_path,options):
    ir,cases=memory_shapes_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,oracle in cases:
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*3; fn.restype=None
        for seed in (0,183):
            p=bytearray((j*17+seed)&255 for j in range(512))
            q=bytearray((j*31+seed+3)&255 for j in range(512))
            out=bytearray([0xcc]*512)
            pb,pp=aligned_bytes(p); qb,qq=aligned_bytes(q); ob,oo=aligned_bytes(out)
            oracle(p,q,out)
            fn(pp,qq,oo)
            assert bytes(pp)==p,name
            assert bytes(qq)==q,name
            assert bytes(oo)==out,name
