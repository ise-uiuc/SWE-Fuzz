import ctypes
import functools
import operator

import pytest

from test_r1_scalar import compile_library, signed


def structural_module():
    declarations,defs,cases=set(),[],[]
    def add(n,outn,body,oracle):
        name=f"structure{len(cases)}"
        v=f"<{n} x i32>"
        defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n%a = load {v}, ptr %p, align 1\n%b = load {v}, ptr %q, align 1\n{body}\nstore <{outn} x i32> %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,n,outn,oracle))
    for n in (8,16):
        v=f"<{n} x i32>"
        for sub in (2,4,n//2):
            sv=f"<{sub} x i32>"
            insert=f"llvm.vector.insert.v{n}i32.v{sub}i32"
            extract=f"llvm.vector.extract.v{sub}i32.v{n}i32"
            declarations.add(f"declare {v} @{insert}({v}, {sv}, i64)")
            declarations.add(f"declare {sv} @{extract}({v}, i64)")
            for idx in range(0,n,sub):
                ex=f"%x = call {sv} @{extract}({v} %b, i64 {idx})\n"
                add(n,sub,ex+f"%r = add {sv} %x, zeroinitializer",lambda a,b,idx=idx,sub=sub:b[idx:idx+sub])
                add(n,n,ex+f"%r = call {v} @{insert}({v} %a, {sv} %x, i64 {idx})",
                    lambda a,b,idx=idx,sub=sub:a[:idx]+b[idx:idx+sub]+a[idx+sub:])
                add(n,n,ex.replace("%b,","%a,")+f"%r = call {v} @{insert}({v} %a, {sv} %x, i64 {idx})",lambda a,b:a)
                add(n,sub,ex+f"%ins = call {v} @{insert}({v} poison, {sv} %x, i64 {idx})\n%r = call {sv} @{extract}({v} %ins, i64 {idx})",
                    lambda a,b,idx=idx,sub=sub:b[idx:idx+sub])
                add(n,n,ex+f"%old = call {sv} @{extract}({v} %a, i64 0)\n%ins = call {v} @{insert}({v} %a, {sv} %old, i64 {idx})\n%r = call {v} @{insert}({v} %ins, {sv} %x, i64 {idx})",
                    lambda a,b,idx=idx,sub=sub:a[:idx]+b[idx:idx+sub]+a[idx+sub:])
                # Two distinct insertions in reverse order exercise canonicalization.
                other=(idx+sub)%n
                add(n,n,ex+f"%y = call {sv} @{extract}({v} %b, i64 {other})\n%ins = call {v} @{insert}({v} %a, {sv} %x, i64 {idx})\n%r = call {v} @{insert}({v} %ins, {sv} %y, i64 {other})",
                    lambda a,b,idx=idx,other=other,sub=sub:[b[j] if idx<=j<idx+sub or other<=j<other+sub else a[j] for j in range(len(a))])
                add(n,sub,f"%wide = zext {v} %a to <{n} x i64>\n%ex = call <{sub} x i64> @llvm.vector.extract.v{sub}i64.v{n}i64(<{n} x i64> %wide, i64 {idx})\n%r = trunc <{sub} x i64> %ex to {sv}",
                    lambda a,b,idx=idx,sub=sub:a[idx:idx+sub])
                declarations.add(f"declare <{sub} x i64> @llvm.vector.extract.v{sub}i64.v{n}i64(<{n} x i64>, i64)")
        for op,fn in [("add",lambda a:sum(a)),("mul",lambda a:functools.reduce(operator.mul,a,1)),
                      ("and",lambda a:functools.reduce(operator.and_,a)),("or",lambda a:functools.reduce(operator.or_,a)),
                      ("xor",lambda a:functools.reduce(operator.xor,a)),("smin",lambda a:min(signed(x,32) for x in a)),
                      ("smax",lambda a:max(signed(x,32) for x in a)),("umin",min),("umax",max)]:
            intrinsic=f"llvm.vector.reduce.{op}.v{n}i32"
            declarations.add(f"declare i32 @{intrinsic}({v})")
            add(n,n,f"%sum = call i32 @{intrinsic}({v} %a)\n%r = insertelement {v} zeroinitializer, i32 %sum, i32 0",
                lambda a,b,fn=fn,n=n:[fn(a)]+[0]*(n-1))
            if op in ("add","mul","and","or","xor"):
                add(n,n,f"%sa = call i32 @{intrinsic}({v} %a)\n%sb = call i32 @{intrinsic}({v} %b)\n%sum = {op} i32 %sa, %sb\n%r = insertelement {v} zeroinitializer, i32 %sum, i32 0",
                    lambda a,b,fn=fn,op=op,n=n:[{"add":operator.add,"mul":operator.mul,"and":operator.and_,"or":operator.or_,"xor":operator.xor}[op](fn(a),fn(b))]+[0]*(n-1))
        for bits in (8,16):
            nv=f"<{n} x i{bits}>"
            for op in ("sadd.sat","uadd.sat","ssub.sat","usub.sat","smin","smax","umin","umax"):
                intrinsic=f"llvm.{op}.v{n}i{bits}"
                declarations.add(f"declare {nv} @{intrinsic}({nv}, {nv})")
                body=f"%na = trunc {v} %a to {nv}\n%nb = trunc {v} %b to {nv}\n%res = call {nv} @{intrinsic}({nv} %na, {nv} %nb)\n%r = zext {nv} %res to {v}"
                def sat(a,b,op=op,bits=bits):
                    result=[]
                    for x,y in zip(a,b):
                        mask=(1<<bits)-1
                        x,y=x&mask,y&mask
                        if op[0]=="s":x,y=signed(x,bits),signed(y,bits)
                        if "min" in op:z=min(x,y)
                        elif "max" in op:z=max(x,y)
                        else:
                            z=x+y if "add" in op else x-y
                            lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if op[0]=="s" else (0,mask)
                            z=min(hi,max(lo,z))
                        result.append(z&mask)
                    return result
                add(n,n,body,sat)
        # Logic of vector comparisons can combine to min/max and a single compare.
        for logic in ("and","or"):
            for pred in ("eq","ne","slt","sgt","ult","ugt"):
                m=f"<{n} x i1>"
                body=f"%ca = icmp {pred} {v} %a, zeroinitializer\n%cb = icmp {pred} {v} %b, zeroinitializer\n%cm = {logic} {m} %ca, %cb\n%r = sext {m} %cm to {v}"
                def combine(a,b,logic=logic,pred=pred):
                    def cmp(x):
                        if pred[0]=="s":x=signed(x,32)
                        return {"eq":x==0,"ne":x!=0,"slt":x<0,"sgt":x>0,"ult":x<0,"ugt":x>0}[pred]
                    return [-int(cmp(x)&cmp(y) if logic=="and" else cmp(x)|cmp(y)) for x,y in zip(a,b)]
                add(n,n,body,combine)
    declarations.add("declare <8 x i32> @llvm.vector.insert.v8i32.v4i32(<8 x i32>, <4 x i32>, i64)")
    defs.append("define <8 x i32> @lane_splice(<8 x i32> %a, <4 x i32> %b) { %r = call <8 x i32> @llvm.vector.insert.v8i32.v4i32(<8 x i32> %a, <4 x i32> %b, i64 4)\nret <8 x i32> %r }")
    return "\n".join(sorted(declarations)+defs),cases


@pytest.mark.parametrize("options",[("-O2",),("-O3","-mcpu=core2")])
def test_subvectors_reductions_and_vector_saturation(run_cli,tmp_path,options):
    ir,cases=structural_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,n,outn,oracle in cases:
        a=[((j+1)*0x12398317)&0xffffffff for j in range(n)]
        b=[((n-j)*0x89175321)&0xffffffff for j in range(n)]
        array=ctypes.c_uint32*n
        aa,bb,out=array(*a),array(*b),(ctypes.c_uint32*outn)()
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*3
        fn.restype=None
        fn(aa,bb,out)
        assert list(out)==[x&0xffffffff for x in oracle(a,b)],name


def test_subvectors_avx2_legalization(run_cli,tmp_path):
    ir,_=structural_module()
    src=tmp_path/"structure.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64","-mcpu=haswell","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("lane_splice:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tvinsertf128\t$1, %xmm1, %ymm0, %ymm0" in body
    assert "\tretq" in body
