import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def native_narrow_module():
    declarations,defs,cases=set(),[],[]
    def add(n,srcbits,dstbits,body,oracle):
        name=f"native{len(cases)}"
        sv=f"<{n} x i{srcbits}>"
        dv=f"<{n} x i{dstbits}>"
        defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n%a = load {sv}, ptr %p, align 1\n%b = load {sv}, ptr %q, align 1\n{body}\nstore {dv} %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,n,srcbits,dstbits,oracle))
    for n,srcbits,dstbits in ((16,16,8),(8,32,16),(16,32,16),(16,32,8),(32,16,8)):
        sv=f"<{n} x i{srcbits}>"
        dv=f"<{n} x i{dstbits}>"
        def constant(k):return "<"+", ".join(f"i{srcbits} {k}" for _ in range(n))+">"
        for op in ("smin","smax","umin"):
            declarations.add(f"declare {sv} @llvm.{op}.v{n}i{srcbits}({sv}, {sv})")
        for mode in ("ss","ss_reverse","su","su_reverse","uu"):
            if mode.startswith("ss"):
                lo,hi=-(1<<(dstbits-1)),(1<<(dstbits-1))-1
            else:lo,hi=0,(1<<dstbits)-1
            if mode=="uu":body=f"%v = call {sv} @llvm.umin.v{n}i{srcbits}({sv} %a, {sv} {constant(hi)})"
            elif mode.endswith("reverse"):
                body=f"%x = call {sv} @llvm.smin.v{n}i{srcbits}({sv} %a, {sv} {constant(hi)})\n%v = call {sv} @llvm.smax.v{n}i{srcbits}({sv} %x, {sv} {constant(lo)})"
            else:
                body=f"%x = call {sv} @llvm.smax.v{n}i{srcbits}({sv} %a, {sv} {constant(lo)})\n%v = call {sv} @llvm.smin.v{n}i{srcbits}({sv} %x, {sv} {constant(hi)})"
            add(n,srcbits,dstbits,body+f"\n%r = trunc {sv} %v to {dv}",
                lambda a,b,mode=mode,srcbits=srcbits,lo=lo,hi=hi:[min(hi,max(lo,signed(x,srcbits) if mode!='uu' else x)) for x in a])
        for op,fn in (("add",lambda a,b:a+b),("sub",lambda a,b:a-b),("mul",lambda a,b:a*b),
                      ("and",lambda a,b:a&b),("or",lambda a,b:a|b),("xor",lambda a,b:a^b)):
            add(n,srcbits,dstbits,f"%v = {op} {sv} %a, %b\n%r = trunc {sv} %v to {dv}",lambda a,b,fn=fn:[fn(x,y) for x,y in zip(a,b)])
    for n,bits in ((16,8),(32,8),(8,16),(16,16)):
        v=f"<{n} x i{bits}>"
        wide=f"<{n} x i{bits*2}>"
        one="<"+", ".join(f"i{bits} 1" for _ in range(n))+">"
        wide_one="<"+", ".join(f"i{bits*2} 1" for _ in range(n))+">"
        for signedness in ("u","s"):
            ext="zext" if signedness=="u" else "sext"
            shift="lshr" if signedness=="u" else "ashr"
            for ceil in (False,True):
                body=f"%wa = {ext} {v} %a to {wide}\n%wb = {ext} {v} %b to {wide}\n%sum = add {wide} %wa, %wb\n"
                body+=f"%round = add {wide} %sum, {wide_one}\n" if ceil else ""
                body+=f"%avg = {shift} {wide} {'%round' if ceil else '%sum'}, {wide_one}\n%r = trunc {wide} %avg to {v}"
                def average(a,b,bits=bits,signedness=signedness,ceil=ceil):
                    if signedness=="s":a,b=[signed(x,bits) for x in a],[signed(x,bits) for x in b]
                    return [(x+y+int(ceil))//2 for x,y in zip(a,b)]
                add(n,bits,bits,body,average)
                # Algebraic average forms avoid overflow without widening.
                logic="or" if ceil else "and"
                body=f"%as = {shift} {v} %a, {one}\n%bs = {shift} {v} %b, {one}\n%both = {logic} {v} %a, %b\n%bit = and {v} %both, {one}\n%sum = add {v} %as, %bs\n%r = add {v} %sum, %bit"
                add(n,bits,bits,body,average)
        for signedness in ("u","s"):
            ext="zext" if signedness=="u" else "sext"
            declarations.add(f"declare {wide} @llvm.abs.v{n}i{bits*2}({wide}, i1)")
            body=f"%wa = {ext} {v} %a to {wide}\n%wb = {ext} {v} %b to {wide}\n%sub = sub {wide} %wa, %wb\n%abs = call {wide} @llvm.abs.v{n}i{bits*2}({wide} %sub, i1 false)\n%r = trunc {wide} %abs to {v}"
            add(n,bits,bits,body,lambda a,b,bits=bits,signedness=signedness:[abs((signed(x,bits)-signed(y,bits)) if signedness=='s' else x-y) for x,y in zip(a,b)])
    return "\n".join(sorted(declarations)+defs),cases


def test_native_saturating_stores_averages_and_absolute_differences(run_cli,tmp_path):
    ir,cases=native_narrow_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    types={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}
    for name,n,srcbits,dstbits,oracle in cases:
        mask=(1<<srcbits)-1
        a=[((j+1)*0x918731)&mask for j in range(n)]
        b=[((n-j)*0x751927)&mask for j in range(n)]
        array=types[srcbits]*n
        aa,bb,out=array(*a),array(*b),(types[dstbits]*n)()
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*3
        fn.restype=None
        fn(aa,bb,out)
        assert list(out)==[x&((1<<dstbits)-1) for x in oracle(a,b)],name


@pytest.mark.parametrize("cpu",["haswell","skylake-avx512"])
def test_native_narrowing_with_legal_vector_types(run_cli,tmp_path,cpu):
    ir,_=native_narrow_module()
    # This explicit average is a stable check for the legalized module.
    ir+='\ndefine <16 x i8> @average(<16 x i8> %a, <16 x i8> %b) { %aa = zext <16 x i8> %a to <16 x i16>\n%bb = zext <16 x i8> %b to <16 x i16>\n%s = add <16 x i16> %aa, %bb\n%t = add <16 x i16> %s, <i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1>\n%u = lshr <16 x i16> %t, <i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1, i16 1>\n%r = trunc <16 x i16> %u to <16 x i8>\nret <16 x i8> %r }\n'
    src=tmp_path/"native.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("average:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tvpavgb\t" in body
    assert "\tretq" in body
