import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def integer_intrinsic_module():
    declarations,defs,cases=set(),[],[]
    def add(bits,body,oracle):
        name=f"intr{len(cases)}"
        t=f"i{bits}"
        prefix=f"%a = trunc i64 %aa to {t}\n%b = trunc i64 %bb to {t}\n%c = trunc i64 %cc to {t}\n" if bits<64 else "%a = add i64 %aa, 0\n%b = add i64 %bb, 0\n%c = add i64 %cc, 0\n"
        ret=f"%ret = zext {t} %r to i64" if bits<64 else "%ret = add i64 %r, 0"
        defs.append(f"define i64 @{name}(i64 %aa, i64 %bb, i64 %cc) {{\n{prefix}{body}\n{ret}\nret i64 %ret\n}}")
        cases.append((name,bits,oracle))
    for bits in (8,16,32,64):
        t=f"i{bits}"
        mask=(1<<bits)-1
        for intrinsic in ("ctpop","ctlz","cttz","bitreverse","abs","bswap"):
            if intrinsic=="bswap" and bits==8:continue
            arg2=", i1 false" if intrinsic in ("ctlz","cttz","abs") else ""
            declarations.add(f"declare {t} @llvm.{intrinsic}.{t}({t}{', i1' if arg2 else ''})")
            def unary(a,b,c,intrinsic=intrinsic,bits=bits):
                if intrinsic=="ctpop":return a.bit_count()
                if intrinsic=="ctlz":return bits-a.bit_length()
                if intrinsic=="cttz":return (a&-a).bit_length()-1 if a else bits
                if intrinsic=="abs":return abs(signed(a,bits))
                if intrinsic=="bswap":return int.from_bytes(a.to_bytes(bits//8,'little'),'big')
                return int(f"{a:0{bits}b}"[::-1],2)
            add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a{arg2})",unary)
            if intrinsic not in ("ctlz","cttz","ctpop"):
                add(bits,f"%x = call {t} @llvm.{intrinsic}.{t}({t} %a{arg2})\n%r = call {t} @llvm.{intrinsic}.{t}({t} %x{arg2})",
                    lambda a,b,c,fn=unary,mask=mask:fn(fn(a,b,c)&mask,b,c))
        for intrinsic in ("smin","smax","umin","umax","sadd.sat","uadd.sat","ssub.sat","usub.sat"):
            declarations.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t})")
            def binary(a,b,c,intrinsic=intrinsic,bits=bits):
                if intrinsic[0]=="s":a,b=signed(a,bits),signed(b,bits)
                if "min" in intrinsic:return min(a,b)
                if "max" in intrinsic:return max(a,b)
                x=a+b if "add" in intrinsic else a-b
                lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if intrinsic[0]=="s" else (0,(1<<bits)-1)
                return min(hi,max(lo,x))
            add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} %b)",binary)
            for k in (0,1,mask):
                add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} {k})",lambda a,b,c,fn=binary,k=k:fn(a,k,c))
            if "min" in intrinsic or "max" in intrinsic:
                add(bits,f"%x = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} %b)\n%r = call {t} @llvm.{intrinsic}.{t}({t} %x, {t} %a)",binary)
        for intrinsic in ("sshl.sat","ushl.sat"):
            declarations.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t})")
            for k in (0,1,bits-1):
                def satshift(a,b,c,k=k,intrinsic=intrinsic,bits=bits):
                    if intrinsic[0]=="s":
                        return min((1<<(bits-1))-1,max(-(1<<(bits-1)),signed(a,bits)<<k))
                    return min((1<<bits)-1,a<<k)
                add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} {k})",satshift)
        for intrinsic in ("smul.fix","umul.fix","smul.fix.sat","umul.fix.sat"):
            declarations.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t}, i32)")
            for k in (0,1,bits//2,bits-1):
                def fixed(a,b,c,k=k,intrinsic=intrinsic,bits=bits):
                    if intrinsic[0]=="s":a,b=signed(a,bits),signed(b,bits)
                    x=(a*b)>>k
                    if intrinsic.endswith("sat"):
                        lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if intrinsic[0]=="s" else (0,(1<<bits)-1)
                        x=min(hi,max(lo,x))
                    return x
                add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} %b, i32 {k})",fixed)
        for intrinsic in ("fshl","fshr"):
            declarations.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t}, {t})")
            for left,right in (("%a","%b"),("%a","%a"),("0","%b"),("%a","0")):
                for k in ("%c","0","1",str(bits-1),str(bits),str(bits+3)):
                    def funnel(a,b,c,left=left,right=right,k=k,bits=bits,intrinsic=intrinsic):
                        x=a if left=="%a" else 0
                        y=a if right=="%a" else b if right=="%b" else 0
                        s=(c if k=="%c" else int(k))%bits
                        pair=(x<<bits)|y
                        return pair>>(bits-s) if intrinsic=="fshl" else pair>>s
                    add(bits,f"%r = call {t} @llvm.{intrinsic}.{t}({t} {left}, {t} {right}, {t} {k})",funnel)
        # Overflow result and flag both remain live.
        for intrinsic in ("sadd","uadd","ssub","usub","smul","umul"):
            pair=f"{{ {t}, i1 }}"
            declarations.add(f"declare {pair} @llvm.{intrinsic}.with.overflow.{t}({t}, {t})")
            for operand in ("%b","0","1"):
                body=f"%p = call {pair} @llvm.{intrinsic}.with.overflow.{t}({t} %a, {t} {operand})\n%v = extractvalue {pair} %p, 0\n%o = extractvalue {pair} %p, 1\n%z = sext i1 %o to {t}\n%r = xor {t} %v, %z"
                def overflow(a,b,c,intrinsic=intrinsic,operand=operand,bits=bits):
                    b=b if operand=="%b" else int(operand)
                    if intrinsic[0]=="s":a,b=signed(a,bits),signed(b,bits)
                    op=intrinsic[1:]
                    x=a+b if op=="add" else a-b if op=="sub" else a*b
                    lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if intrinsic[0]=="s" else (0,(1<<bits)-1)
                    return x^(-1 if x<lo or x>hi else 0)
                add(bits,body,overflow)
    return "\n".join(sorted(declarations)+defs),cases


@pytest.mark.parametrize("options", [("-O2",), ("-O3","-mcpu=core2"), ("-O0",)])
def test_integer_intrinsic_folds(run_cli,tmp_path,options):
    ir,cases=integer_intrinsic_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,oracle in cases:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_uint64]*3
        fn.restype=ctypes.c_uint64
        mask=(1<<bits)-1
        for a,b,c in [(0,1,0),(1,0,1),(7,3,3),(mask,2,bits),
                      (1<<(bits-1),mask,bits+1),(mask//3,mask//7,2)]:
            assert fn(a,b,c)==oracle(a,b,c)&mask,(name,a,b,c)
