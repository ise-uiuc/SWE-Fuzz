import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def memory_module():
    definitions,cases = [],[]
    def add(body, oracle):
        name = f"m{len(cases)}"
        definitions.append(f"define i64 @{name}(ptr %p, ptr %q, i64 %x) {{\n{body}\nret i64 %r\n}}")
        cases.append((name,oracle))
    for bits in (8,16,32,64):
        t=f"i{bits}"
        size=bits//8
        mask=(1<<bits)-1
        for offset in (0,1,8):
            for volatile in ("", "volatile "):
                for ext in ("zext","sext") if bits<64 else ("",):
                    ret = f"%r = {ext} {t} %v to i64" if ext else "%r = add i64 %v, 0"
                    add(f"%ptr = getelementptr i8, ptr %p, i64 {offset}\n%v = load {volatile}{t}, ptr %ptr, align 1\n{ret}",
                        lambda p,q,x,offset=offset,size=size,bits=bits,ext=ext: signed(int.from_bytes(p[offset:offset+size],'little'),bits) if ext=="sext" else int.from_bytes(p[offset:offset+size],'little'))
        for op,k in (("and",255),("or",256),("xor",1),("add",1)):
            k &= mask
            ext = f"%r = zext {t} %v to i64" if bits<64 else "%r = add i64 %v, 0"
            def modify(p,q,x,bits=bits,size=size,op=op,k=k):
                old=int.from_bytes(p[:size],'little')
                new={"and":old&k,"or":old|k,"xor":old^k,"add":old+k}[op]&((1<<bits)-1)
                p[:size]=new.to_bytes(size,'little')
                return old
            add(f"%v = load {t}, ptr %p, align 1\n%new = {op} {t} %v, {k}\nstore {t} %new, ptr %p, align 1\n{ext}",modify)
        for shift in range(0,bits,8):
            if bits==8: continue
            add(f"%v = load {t}, ptr %p, align 1\n%s = lshr {t} %v, {shift}\n%b = trunc {t} %s to i8\n%r = zext i8 %b to i64",
                lambda p,q,x,shift=shift:p[shift//8])
        # Store forwarding, truncating stores, and mixed overlapping accesses.
        trunc = f"%v = trunc i64 %x to {t}\n" if bits<64 else "%v = add i64 %x, 0\n"
        ext = f"%r = zext {t} %ld to i64" if bits<64 else "%r = add i64 %ld, 0"
        def forward(p,q,x,size=size,mask=mask):
            p[:size]=(x&mask).to_bytes(size,'little')
            return x&mask
        add(trunc+f"store {t} %v, ptr %p, align 1\n%ld = load {t}, ptr %p, align 1\n{ext}",forward)
        for count in (2,4,8):
            body=[]
            for j in range(count):
                body.append(f"%s{j} = getelementptr i8, ptr %p, i64 {j*size}")
                body.append(f"store {t} {((j+1)*37)&mask}, ptr %s{j}, align 1")
            body.append("%r = load i64, ptr %p, align 1")
            def stores(p,q,x,count=count,size=size,mask=mask):
                for j in range(count): p[j*size:(j+1)*size]=(((j+1)*37)&mask).to_bytes(size,'little')
                return int.from_bytes(p[:8],'little')
            add("\n".join(body),stores)
            body=[]
            for j in range(count):
                body.extend([f"%s{j} = getelementptr i8, ptr %p, i64 {j*size}",
                             f"%d{j} = getelementptr i8, ptr %q, i64 {j*size}",
                             f"%v{j} = load {t}, ptr %s{j}, align 1"])
            for j in range(count): body.append(f"store {t} %v{j}, ptr %d{j}, align 1")
            body.append("%r = load i64, ptr %q, align 1")
            def copies(p,q,x,count=count,size=size):
                q[:count*size]=p[:count*size]
                return int.from_bytes(q[:8],'little')
            add("\n".join(body),copies)
    for length in (1,3,8,16,31,64):
        def memset(p,q,x,length=length):
            q[:length]=bytes([x&255])*length
            return int.from_bytes(q[:8],'little')
        add(f"%b = trunc i64 %x to i8\ncall void @llvm.memset.p0.i64(ptr %q, i8 %b, i64 {length}, i1 false)\n%r = load i64, ptr %q, align 1",memset)
        for intrinsic in ("memcpy","memmove"):
            def memcpy(p,q,x,length=length):
                q[:length]=p[:length]
                return int.from_bytes(q[:8],'little')
            add(f"call void @llvm.{intrinsic}.p0.p0.i64(ptr %q, ptr %p, i64 {length}, i1 false)\n%r = load i64, ptr %q, align 1",memcpy)
    add("%a = load float, ptr %p, align 1\nstore float %a, ptr %q, align 1\n%r = load i64, ptr %q, align 1",
        lambda p,q,x: copy_float(p,q))
    # Wide loads whose disjoint uses enable SliceUpLoad.
    for bits in (64,128):
        body=[f"%v = load i{bits}, ptr %p, align 1"]
        for j in range(bits//16):
            body.extend([f"%s{j} = lshr i{bits} %v, {j*16}", f"%e{j} = trunc i{bits} %s{j} to i16",
                         f"%z{j} = zext i16 %e{j} to i64"])
            if j: body.append(f"%sum{j} = add i64 {'%z0' if j==1 else '%sum'+str(j-1)}, %z{j}")
        body.append(f"%r = add i64 %sum{bits//16-1}, 0")
        add("\n".join(body), lambda p,q,x,bits=bits:sum(int.from_bytes(p[j:j+2],'little') for j in range(0,bits//8,2)))
    # Atomic/volatile accesses preserve their ordering while surrounding casts fold.
    add("%v = trunc i64 %x to i8\nstore atomic i8 %v, ptr %p release, align 1\n%ld = load atomic i8, ptr %p acquire, align 1\n%r = zext i8 %ld to i64",
        lambda p,q,x: store_byte(p,x))
    declarations="""
declare void @llvm.memset.p0.i64(ptr, i8, i64, i1)
declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1)
declare void @llvm.memmove.p0.p0.i64(ptr, ptr, i64, i1)
"""
    return declarations+"\n".join(definitions),cases


def copy_float(p,q):
    q[:4]=p[:4]
    return int.from_bytes(q[:8],'little')


def store_byte(p,x):
    p[0]=x&255
    return x&255


@pytest.mark.parametrize("options", [
    ("-O2",),
    ("-O3", "-combiner-stress-load-slicing", "-combiner-reduce-load-op-store-width-force-narrowing-profitable"),
    ("-O1", "-combiner-store-merging=false", "-combiner-global-alias-analysis", "-combiner-use-tbaa"),
])
def test_memory_combines_and_ordering(run_cli,tmp_path,options):
    ir,cases=memory_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,oracle in cases:
        for x in (0,0x123456789abcdef0,0xffffffffffffffff):
            p=bytearray((j*29+7)&255 for j in range(128))
            q=bytearray((j*13+19)&255 for j in range(128))
            array=ctypes.c_ubyte*128
            pp,qq=array(*p),array(*q)
            fn=getattr(lib,name)
            fn.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64]
            fn.restype=ctypes.c_uint64
            expected=oracle(p,q,x)&((1<<64)-1)
            assert fn(pp,qq,x)==expected, (name,x)
            assert bytes(pp)==bytes(p),name
            assert bytes(qq)==bytes(q),name
