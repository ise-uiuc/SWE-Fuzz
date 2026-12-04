import ctypes

import pytest

from test_r1_scalar import compile_library


def memory_idiom_module():
    defs,cases=[],[]
    def add(body,oracle):
        name=f"memidiom{len(cases)}"
        defs.append(f"define i64 @{name}(ptr %p, ptr %q, i64 %x, i32 %idx) {{\n{body}\nret i64 %r\n}}")
        cases.append((name,oracle))
    for width in (16,32,64):
        for chunk in (8,16):
            if chunk>=width:continue
            count=width//chunk
            for order in ("little","big"):
                for volatile in ("","volatile "):
                    body=[]
                    for j in range(count):
                        body.extend([f"%p{j} = getelementptr i8, ptr %p, i64 {j*chunk//8}",
                                     f"%v{j} = load {volatile}i{chunk}, ptr %p{j}, align 1",
                                     f"%e{j} = zext i{chunk} %v{j} to i{width}",
                                     f"%s{j} = shl i{width} %e{j}, {(j if order=='little' else count-j-1)*chunk}"])
                        if j:body.append(f"%o{j} = or i{width} {'%s0' if j==1 else '%o'+str(j-1)}, %s{j}")
                    body.append(f"%r = zext i{width} %o{count-1} to i64" if width<64 else f"%r = add i64 %o{count-1}, 0")
                    def pack(p,q,x,idx,width=width,chunk=chunk,order=order):
                        size=chunk//8
                        values=[int.from_bytes(p[j:j+size],'little') for j in range(0,width//8,size)]
                        return sum(v<<((j if order=='little' else len(values)-j-1)*chunk) for j,v in enumerate(values))
                    add("\n".join(body),pack)
            for volatile in ("","volatile "):
                body=[]
                for j in range(count):
                    body.extend([f"%s{j} = lshr i64 %x, {j*chunk}",f"%v{j} = trunc i64 %s{j} to i{chunk}",
                                 f"%p{j} = getelementptr i8, ptr %p, i64 {j*chunk//8}",
                                 f"store {volatile}i{chunk} %v{j}, ptr %p{j}, align 1"])
                body.append("%r = load i64, ptr %p, align 1")
                def unpack(p,q,x,idx,width=width):
                    size=width//8
                    p[:size]=(x&((1<<width)-1)).to_bytes(size,'little')
                    return int.from_bytes(p[:8],'little')
                add("\n".join(body),unpack)
    for n,bits in ((4,32),(8,16),(16,8),(8,32),(4,64)):
        v=f"<{n} x i{bits}>"
        for idx in ("0",str(n-1),"%idx"):
            body=f"%vec = load {v}, ptr %p, align 1\n%val = trunc i64 %x to i{bits}\n%new = insertelement {v} %vec, i{bits} %val, i32 {idx}\nstore {v} %new, ptr %p, align 1\n%r = load i64, ptr %p, align 1" if bits<64 else f"%vec = load {v}, ptr %p, align 1\n%new = insertelement {v} %vec, i64 %x, i32 {idx}\nstore {v} %new, ptr %p, align 1\n%r = load i64, ptr %p, align 1"
            def lane(p,q,x,j,idx=idx,bits=bits):
                k=j if idx=="%idx" else int(idx)
                size=bits//8
                p[k*size:(k+1)*size]=(x&((1<<bits)-1)).to_bytes(size,'little')
                return int.from_bytes(p[:8],'little')
            add(body,lane)
        # Store-merging candidates made from extracted vector elements.
        body=[f"%vec = load {v}, ptr %p, align 1"]
        for j in range(n):
            body.extend([f"%e{j} = extractelement {v} %vec, i32 {j}",
                         f"%q{j} = getelementptr i8, ptr %q, i64 {j*bits//8}",
                         f"store i{bits} %e{j}, ptr %q{j}, align 1"])
        body.append("%r = load i64, ptr %q, align 1")
        def copy_vector(p,q,x,idx,size=n*bits//8):
            q[:size]=p[:size]
            return int.from_bytes(q[:8],'little')
        add("\n".join(body),copy_vector)
    # Select-of-load and load-of-select, with matching and mismatching widths.
    for bits in (8,16,32,64):
        for volatile in ("","volatile "):
            body=f"%a = load {volatile}i{bits}, ptr %p, align 1\n%b = load {volatile}i{bits}, ptr %q, align 1\n%cmp = icmp eq i64 %x, 0\n%v = select i1 %cmp, i{bits} %a, i{bits} %b\n"
            body+=f"%r = zext i{bits} %v to i64" if bits<64 else "%r = add i64 %v, 0"
            add(body,lambda p,q,x,idx,bits=bits:int.from_bytes((p if x==0 else q)[:bits//8],'little'))
        body=f"%cmp = icmp eq i64 %x, 0\n%ptr = select i1 %cmp, ptr %p, ptr %q\n%v = load i{bits}, ptr %ptr, align 1\n"
        body+=f"%r = sext i{bits} %v to i64" if bits<64 else "%r = add i64 %v, 0"
        add(body,lambda p,q,x,idx,bits=bits:int.from_bytes((p if x==0 else q)[:bits//8],'little',signed=True))
    # Partial store forwarding includes smaller loads at byte offsets.
    for offset,bits in ((0,8),(3,8),(2,16),(4,32)):
        body=f"store i64 %x, ptr %p, align 1\n%ptr = getelementptr i8, ptr %p, i64 {offset}\n%ld = load i{bits}, ptr %ptr, align 1\n%r = zext i{bits} %ld to i64"
        def partial(p,q,x,idx,offset=offset,bits=bits):
            p[:8]=x.to_bytes(8,'little')
            return int.from_bytes(p[offset:offset+bits//8],'little')
        add(body,partial)
    return "\n".join(defs),cases


@pytest.mark.parametrize("options",[("-O2",),("-O3","-combiner-global-alias-analysis","-combiner-shrink-load-replace-store-with-store", "-combiner-stress-load-slicing")])
def test_memory_packing_partial_forwarding_and_lane_stores(run_cli,tmp_path,options):
    ir,cases=memory_idiom_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    array=ctypes.c_ubyte*128
    for name,oracle in cases:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.c_uint32]
        fn.restype=ctypes.c_uint64
        for x in (0,0x9876543210abcdef):
            for idx in (0,3):
                p=bytearray((j*17+13)&255 for j in range(128))
                q=bytearray((j*31+7)&255 for j in range(128))
                pp,qq=array(*p),array(*q)
                expected=oracle(p,q,x,idx)&((1<<64)-1)
                assert fn(pp,qq,x,idx)==expected,name
                assert bytes(pp)==bytes(p),name
                assert bytes(qq)==bytes(q),name
