import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def narrowing_module():
    decl,defs,cases=set(),[],[]
    def add(n,body,oracle):
        name=f"narrow{len(cases)}"
        v=f"<{n} x i32>"
        defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n%a = load {v}, ptr %p, align 1\n{body}\nstore {v} %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,n,oracle))
    for n in (4,8,16):
        v=f"<{n} x i32>"
        for srcbits,dstbits in ((16,8),(32,8),(32,16)):
            s=f"<{n} x i{srcbits}>"
            d=f"<{n} x i{dstbits}>"
            prefix=f"%src = trunc {v} %a to {s}\n" if srcbits<32 else f"%src = add {v} %a, zeroinitializer\n"
            def constant(k):return "<"+", ".join(f"i{srcbits} {k}" for _ in range(n))+">"
            for op in ("smin","smax","umin","umax"):
                decl.add(f"declare {s} @llvm.{op}.v{n}i{srcbits}({s}, {s})")
            for pattern in ("signed_low_first","signed_high_first","unsigned","signed_unsigned_low","signed_unsigned_high","signed_unsigned_umin"):
                lo=-(1<<(dstbits-1))
                hi=(1<<(dstbits-1))-1
                umax=(1<<dstbits)-1
                if pattern=="signed_low_first":
                    body=f"%x = call {s} @llvm.smax.v{n}i{srcbits}({s} %src, {s} {constant(lo)})\n%y = call {s} @llvm.smin.v{n}i{srcbits}({s} %x, {s} {constant(hi)})"
                elif pattern=="signed_high_first":
                    body=f"%x = call {s} @llvm.smin.v{n}i{srcbits}({s} %src, {s} {constant(hi)})\n%y = call {s} @llvm.smax.v{n}i{srcbits}({s} %x, {s} {constant(lo)})"
                elif pattern=="unsigned":
                    body=f"%y = call {s} @llvm.umin.v{n}i{srcbits}({s} %src, {s} {constant(umax)})"
                elif pattern=="signed_unsigned_high":
                    body=f"%x = call {s} @llvm.smin.v{n}i{srcbits}({s} %src, {s} {constant(umax)})\n%y = call {s} @llvm.smax.v{n}i{srcbits}({s} %x, {s} zeroinitializer)"
                else:
                    op="umin" if pattern.endswith("umin") else "smin"
                    body=f"%x = call {s} @llvm.smax.v{n}i{srcbits}({s} %src, {s} zeroinitializer)\n%y = call {s} @llvm.{op}.v{n}i{srcbits}({s} %x, {s} {constant(umax)})"
                def clamp(a,pattern=pattern,srcbits=srcbits,dstbits=dstbits):
                    result=[]
                    for x in a:
                        x=x&((1<<srcbits)-1)
                        if pattern.startswith("signed"):x=signed(x,srcbits)
                        lo,hi=(-(1<<(dstbits-1)),(1<<(dstbits-1))-1) if pattern in ("signed_low_first","signed_high_first") else (0,(1<<dstbits)-1)
                        result.append(min(hi,max(lo,x))&((1<<dstbits)-1))
                    return result
                add(n,prefix+body+f"\n%z = trunc {s} %y to {d}\n%r = zext {d} %z to {v}",clamp)
            # Build, cast, and truncate chains at different element sizes.
            for ext in ("zext","sext"):
                for op,fn in [("add",lambda x,k:x+k),("mul",lambda x,k:x*k),("xor",lambda x,k:x^k)]:
                    body=prefix+f"%wide = {ext} {s} %src to <{n} x i64>\n%op = {op} <{n} x i64> %wide, <"+", ".join("i64 7" for _ in range(n))+f">\n%z = trunc <{n} x i64> %op to {d}\n%r = zext {d} %z to {v}"
                    add(n,body,lambda a,fn=fn,ext=ext,srcbits=srcbits,dstbits=dstbits:[fn(signed(x,srcbits) if ext=="sext" else x&((1<<srcbits)-1),7)&((1<<dstbits)-1) for x in a])
            for shift in (1,dstbits-1,srcbits-1):
                sh=constant(shift)
                for op,fn in [("shl",lambda x,k:x<<k),("lshr",lambda x,k:x>>k),
                              ("ashr",lambda x,k,srcbits=srcbits:signed(x,srcbits)>>k)]:
                    add(n,prefix+f"%x = {op} {s} %src, {sh}\n%z = trunc {s} %x to {d}\n%r = zext {d} %z to {v}",
                        lambda a,fn=fn,shift=shift,srcbits=srcbits,dstbits=dstbits:[fn(x&((1<<srcbits)-1),shift)&((1<<dstbits)-1) for x in a])
    return "\n".join(sorted(decl)+defs),cases


def test_saturating_truncates_and_vector_extension_chains(run_cli,tmp_path):
    ir,cases=narrowing_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    for name,n,oracle in cases:
        array=ctypes.c_uint32*n
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*2
        fn.restype=None
        for vals in ([0,1,127,128,255,256,32767,32768,65535,0xffffffff,0x80000000,7,19,37,91,1000],
                     [0xffffffff-j*193 for j in range(16)]):
            a=vals[:n]
            aa,out=array(*a),array()
            fn(aa,out)
            assert list(out)==oracle(a),name


@pytest.mark.parametrize("cpu",["haswell","skylake-avx512"])
def test_saturating_truncate_hardware(run_cli,tmp_path,cpu):
    ir,_=narrowing_module()
    src=tmp_path/"narrow.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    # The small destination type is legalized via signed clamp operations.
    body=r.stdout.split("narrow0:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tvpmaxsw\t" in body
    assert "\tvpminsw\t" in body
    assert "\tretq" in body
