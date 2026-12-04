"""Fixed vector insert/extract and bitcast/shuffle chains through the CLI."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def vector_cast_module():
    defs, cases, declarations = [], [], set()
    def vt(n,b): return f"<{n} x i{b}>"
    def const_mask(mask): return '<'+', '.join(f'i32 {j}' for j in mask)+'>'
    def add(body, size, oracle):
        name=f"vcast{len(cases)}"
        defs.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{body}\nret void\n}}")
        cases.append((name,size,n*bits//8,oracle))
    def shuffle(t,x,y,mask,name):
        return f"%{name} = shufflevector {t} {x}, {t} {y}, <{len(mask)} x i32> {const_mask(mask)}\n"
    for bits in (8,16,32,64):
        for n in (4,8,16):
            t=vt(n,bits)
            size=n*bits//8
            prefix=f"%a = load {t}, ptr %pa, align 1\n%b = load {t}, ptr %pb, align 1\n"
            for sub in (n//4,n//2):
                s=vt(sub,bits)
                insert=f"llvm.vector.insert.v{n}i{bits}.v{sub}i{bits}"
                extract=f"llvm.vector.extract.v{sub}i{bits}.v{n}i{bits}"
                declarations.add(f"declare {t} @{insert}({t}, {s}, i64 immarg)")
                declarations.add(f"declare {s} @{extract}({t}, i64 immarg)")
                for idx in (0,n-sub):
                    for oldidx in (0,n-sub):
                        body=prefix+f"%sub = call {s} @{extract}({t} %b, i64 {oldidx})\n%v = call {t} @{insert}({t} %a, {s} %sub, i64 {idx})\nstore {t} %v, ptr %out, align 1"
                        def oracle(a,b,idx=idx,oldidx=oldidx,sub=sub,bits=bits):
                            e=bits//8
                            return a[:idx*e]+b[oldidx*e:(oldidx+sub)*e]+a[(idx+sub)*e:]
                        add(body,size,oracle)
                        # Replace two disjoint subranges in reverse order.
                        if idx!=oldidx:
                            body=prefix+f"%sub = call {s} @{extract}({t} %b, i64 {oldidx})\n%sub2 = call {s} @{extract}({t} %b, i64 {idx})\n%v = call {t} @{insert}({t} %a, {s} %sub, i64 {idx})\n%w = call {t} @{insert}({t} %v, {s} %sub2, i64 {oldidx})\nstore {t} %w, ptr %out, align 1"
                            def oracle2(a,b,idx=idx,oldidx=oldidx,sub=sub,bits=bits):
                                e=bits//8
                                out=bytearray(a)
                                out[idx*e:(idx+sub)*e]=b[oldidx*e:(oldidx+sub)*e]
                                out[oldidx*e:(oldidx+sub)*e]=b[idx*e:(idx+sub)*e]
                                return bytes(out)
                            add(body,size,oracle2)
                    # Extend/extract/truncate cancellation with mismatching sizes.
                    if bits<64:
                        wide=vt(n,bits*2); small=vt(sub,bits*2)
                        extwide=f"llvm.vector.extract.v{sub}i{bits*2}.v{n}i{bits*2}"
                        declarations.add(f"declare {small} @{extwide}({wide}, i64 immarg)")
                        for ext in ("sext","zext"):
                            body=prefix+f"%wide = {ext} {t} %a to {wide}\n%sub = call {small} @{extwide}({wide} %wide, i64 {idx})\n%tr = trunc {small} %sub to {s}\nstore {s} %tr, ptr %out, align 1"
                            add(body,sub*bits//8,lambda a,b,idx=idx,sub=sub,bits=bits:a[idx*bits//8:(idx+sub)*bits//8])
            # Merge inner and outer shuffle masks across bitcasts in both
            # directions, including masks which can't be represented coarsely.
            for otherbits in (8,16,32,64):
                if otherbits==bits or size*8%otherbits: continue
                m=size*8//otherbits
                u=vt(m,otherbits)
                for inner in (list(reversed(range(n))), [(j+n//2)%(2*n) for j in range(n)], [j if j%2==0 else j+n for j in range(n)]):
                    for outer in (list(reversed(range(m))), [(j^1)%m for j in range(m)], [(j+1)%m for j in range(m)]):
                        body=prefix+shuffle(t,"%a","%b",inner,"s")+f"%bc = bitcast {t} %s to {u}\n"+shuffle(u,"%bc","poison",outer,"r")+f"store {u} %r, ptr %out, align 1"
                        def oracle(a,b,inner=inner,outer=outer,bits=bits,otherbits=otherbits):
                            e=bits//8; f=otherbits//8
                            source=a+b
                            mid=b''.join(source[j*e:(j+1)*e] for j in inner)
                            return b''.join(mid[j*f:(j+1)*f] for j in outer)
                        add(body,size,oracle)
            # Extract-and-trunc of higher element portions with both constant
            # and dynamic indices. Result is stored with its exact narrow type.
            if bits>8:
                for narrow in (8,bits//2):
                    for idx in (0,n-1):
                        for shift in (0,narrow,bits-narrow):
                            body=prefix+f"%x = extractelement {t} %a, i32 {idx}\n%shift = lshr i{bits} %x, {shift}\n%tr = trunc i{bits} %shift to i{narrow}\nstore i{narrow} %tr, ptr %out, align 1"
                            add(body,narrow//8,lambda a,b,bits=bits,narrow=narrow,idx=idx,shift=shift:((int.from_bytes(a[idx*bits//8:(idx+1)*bits//8],'little')>>shift)&((1<<narrow)-1)).to_bytes(narrow//8,'little'))
    return '\n'.join(sorted(declarations)+defs),cases


@pytest.mark.parametrize("options",[("-O2",),("-O3","-mcpu=haswell","-combiner-topological-sorting=true")])
def test_vector_subranges_and_shuffle_bitcasts(run_cli,tmp_path,options):
    ir,cases=vector_cast_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    array=ctypes.c_ubyte*128
    for name,size,input_size,oracle in cases:
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*3; fn.restype=None
        for seed in (0,71):
            a=bytes((j*29+seed)&255 for j in range(128)); b=bytes((j*71+seed+13)&255 for j in range(128))
            aa,bb,out=array(*a),array(*b),array(*([0xa5]*128))
            fn(aa,bb,out)
            expected=oracle(a[:input_size],b[:input_size])
            assert bytes(out)==expected+bytes([0xa5])*(128-size),(name,seed)
