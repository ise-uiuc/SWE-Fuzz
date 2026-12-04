import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def vector_module():
    definitions, cases = [], []
    def add(n, bits, body, oracle):
        name = f"v{len(cases)}"
        v = f"<{n} x i{bits}>"
        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, i32 %idx) {{\n"
                           f"%a = load {v}, ptr %p, align 1\n%b = load {v}, ptr %q, align 1\n"
                           f"{body}\nstore {v} %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,n,bits,oracle))
    for n,bits in [(2,64),(3,32),(4,32),(8,16),(16,8),(8,32),(16,32),(4,64),(2,16),(8,8)]:
        v = f"<{n} x i{bits}>"
        def const(k):
            return "<"+", ".join(f"i{bits} {k}" for _ in range(n))+">"
        for op,fn in [("add",lambda a,b:a+b),("sub",lambda a,b:a-b),
                      ("mul",lambda a,b:a*b),("and",lambda a,b:a&b),
                      ("or",lambda a,b:a|b),("xor",lambda a,b:a^b)]:
            add(n,bits,f"%r = {op} {v} %a, %b",lambda a,b,i,fn=fn:[fn(x,y) for x,y in zip(a,b)])
            for k in (0,1,-1,7):
                add(n,bits,f"%x = {op} {v} %a, {const(k)}\n%r = {op} {v} %x, %b",
                    lambda a,b,i,fn=fn,k=k:[fn(fn(x,k),y) for x,y in zip(a,b)])
        for op,fn in [("shl",lambda a,k:a<<k),("lshr",lambda a,k:a>>k),
                      ("ashr",lambda a,k,bits=bits:signed(a,bits)>>k)]:
            for k in (1,3,bits-1):
                add(n,bits,f"%r = {op} {v} %a, {const(k)}",lambda a,b,i,fn=fn,k=k:[fn(x,k) for x in a])
        masks = [list(range(n)), list(reversed(range(n))), [0]*n,
                 [n]*n, list(range(n,2*n)), [j//2+(j%2)*n for j in range(n)],
                 [j if j%2==0 else j+n for j in range(n)],
                 [(j+1)%n for j in range(n)]]
        for mask in masks:
            mv = "<"+", ".join(f"i32 {j}" for j in mask)+">"
            add(n,bits,f"%r = shufflevector {v} %a, {v} %b, <{n} x i32> {mv}",
                lambda a,b,i,m=mask:[(a+b)[j] for j in m])
            add(n,bits,f"%s = shufflevector {v} %a, {v} %b, <{n} x i32> {mv}\n%r = add {v} %s, %a",
                lambda a,b,i,m=mask:[(a+b)[j]+a[k] for k,j in enumerate(m)])
        for pred in ("eq","slt","ult"):
            cv = f"<{n} x i1>"
            add(n,bits,f"%cmp = icmp {pred} {v} %a, %b\n%r = select {cv} %cmp, {v} %a, {v} %b",
                lambda a,b,i,pred=pred,bits=bits:[x if (x==y if pred=="eq" else signed(x,bits)<signed(y,bits) if pred=="slt" else x<y) else y for x,y in zip(a,b)])
            add(n,bits,f"%cmp = icmp {pred} {v} %a, %b\n%r = sext {cv} %cmp to {v}",
                lambda a,b,i,pred=pred,bits=bits:[-int(x==y if pred=="eq" else signed(x,bits)<signed(y,bits) if pred=="slt" else x<y) for x,y in zip(a,b)])
        for idx in ("0", str(n-1), "%idx"):
            add(n,bits,f"%x = extractelement {v} %b, i32 {idx}\n%r = insertelement {v} %a, i{bits} %x, i32 {idx}",
                lambda a,b,i,idx=idx:a[:(j:=i if idx=="%idx" else int(idx))]+[b[j]]+a[j+1:])
        # Build-vector from scalar extracts, with duplication and reordering.
        body = []
        for j in range(n):
            body.append(f"%e{j} = extractelement {v} %a, i32 {(j*3)%n}")
            prev = "poison" if j==0 else f"%t{j-1}"
            dst = "%r" if j==n-1 else f"%t{j}"
            body.append(f"{dst} = insertelement {v} {prev}, i{bits} %e{j}, i32 {j}")
        add(n,bits,"\n".join(body),lambda a,b,i,n=n:[a[(j*3)%n] for j in range(n)])
        if bits>8:
            nv = f"<{n} x i{bits//2}>"
            for ext in ("sext","zext"):
                add(n,bits,f"%t = trunc {v} %a to {nv}\n%r = {ext} {nv} %t to {v}",
                    lambda a,b,i,ext=ext,bits=bits:[signed(x,bits//2) if ext=="sext" else x&((1<<(bits//2))-1) for x in a])
        add(n,bits,f"%t = bitcast {v} %a to i{n*bits}\n%r = bitcast i{n*bits} %t to {v}",lambda a,b,i:a)
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-mcpu=x86-64"), ("-O3", "-mcpu=core2"),
                                    ("-O1", "-combiner-stress-load-slicing")])
def test_vector_arithmetic_shuffles_and_casts(run_cli, tmp_path, options):
    ir,cases = vector_module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    types = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}
    for name,n,bits,oracle in cases:
        mask = (1<<bits)-1
        a = [((j+1)*0x81930507)&mask for j in range(n)]
        b = [((n-j)*0x17513b29)&mask for j in range(n)]
        array = types[bits]*n
        aa,bb,out = array(*a),array(*b),array()
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3+[ctypes.c_uint32]
        fn.restype = None
        for idx in (0,n//2,n-1):
            fn(aa,bb,out,idx)
            assert list(out) == [x&mask for x in oracle(a,b,idx)], (name,idx)


@pytest.mark.parametrize("cpu,opcode", [("haswell","vpaddb"),("skylake-avx512","vpaddb"),
                                       ("x86-64","paddb")])
def test_vector_target_legalization(run_cli, tmp_path, cpu, opcode):
    ir,_ = vector_module()
    ir += "\ndefine <16 x i8> @byte_add(<16 x i8> %a, <16 x i8> %b) { %r = add <16 x i8> %a, %b\nret <16 x i8> %r }\n"
    src = tmp_path / "vectors.ll"
    src.write_text(ir)
    result = run_cli("-mtriple=x86_64", "-O2", f"-mcpu={cpu}", str(src), "-o", "-", timeout=90)
    assert result.exit_code == 0, result.stderr
    body = result.stdout.split("byte_add:",1)[1].split(".Lfunc_end",1)[0]
    assert f"\t{opcode}\t" in body
    assert "\tretq" in body
