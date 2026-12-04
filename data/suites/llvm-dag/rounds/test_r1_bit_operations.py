import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def bit_operation_module():
    decl,defs,cases=set(),[],[]
    for bits in (16,32,64):
        t=f"i{bits}"
        mask=(1<<bits)-1
        def add(body,oracle):
            name=f"bits{len(cases)}"
            prefix=f"%a = trunc i64 %aa to {t}\n%b = trunc i64 %bb to {t}\n" if bits<64 else "%a = add i64 %aa, 0\n%b = add i64 %bb, 0\n"
            ret=f"%ret = zext {t} %r to i64" if bits<64 else "%ret = add i64 %r, 0"
            defs.append(f"define i64 @{name}(i64 %aa, i64 %bb) {{\n{prefix}{body}\n{ret}\nret i64 %ret\n}}")
            cases.append((name,bits,oracle))
        for intrinsic in ("pext","pdep","clmul","smulh","umulh"):
            decl.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t})")
            for operand in ("%b","0","1","8","15",str(mask),str(mask//3)):
                def oracle(a,b,intrinsic=intrinsic,operand=operand,bits=bits):
                    b=b if operand=="%b" else int(operand)
                    if intrinsic in ("smulh","umulh"):
                        if intrinsic=="smulh":a,b=signed(a,bits),signed(b,bits)
                        return (a*b)>>bits
                    r=0
                    if intrinsic=="clmul":
                        for j in range(bits):
                            if (b>>j)&1:r^=a<<j
                    else:
                        k=0
                        for j in range(bits):
                            if (b>>j)&1:
                                r|=((a>>j)&1)<<k if intrinsic=="pext" else ((a>>k)&1)<<j
                                k+=1
                    return r
                add(f"%r = call {t} @llvm.{intrinsic}.{t}({t} %a, {t} {operand})",oracle)
        for intrinsic in ("bswap","bitreverse","ctpop","ctlz","cttz"):
            extra=", i1 false" if intrinsic in ("ctlz","cttz") else ""
            decl.add(f"declare {t} @llvm.{intrinsic}.{t}({t}{', i1' if extra else ''})")
            def transform(x,intrinsic=intrinsic,bits=bits):
                x&=(1<<bits)-1
                if intrinsic=="bswap":return int.from_bytes(x.to_bytes(bits//8,'little'),'big')
                if intrinsic=="bitreverse":return int(f"{x:0{bits}b}"[::-1],2)
                if intrinsic=="ctpop":return x.bit_count()
                if intrinsic=="ctlz":return bits-x.bit_length()
                return (x&-x).bit_length()-1 if x else bits
            for shift in (1,8,bits//2,bits-8):
                for op in ("shl","lshr"):
                    add(f"%x = {op} {t} %a, {shift}\n%r = call {t} @llvm.{intrinsic}.{t}({t} %x{extra})",
                        lambda a,b,shift=shift,op=op,fn=transform:fn(a<<shift if op=="shl" else a>>shift))
            for k in (255,mask&~255,mask//3):
                add(f"%x = and {t} %a, {k}\n%r = call {t} @llvm.{intrinsic}.{t}({t} %x{extra})",lambda a,b,k=k,fn=transform:fn(a&k))
        # Funnel identity reconstruction and consecutive-load folding.
        for intrinsic in ("fshl","fshr"):
            decl.add(f"declare {t} @llvm.{intrinsic}.{t}({t}, {t}, {t})")
            amount=3
            lo=amount if intrinsic=="fshl" else bits-amount
            hi=bits-lo
            add(f"%x = lshr {t} %a, {lo}\n%y = shl {t} %a, {hi}\n%r = call {t} @llvm.{intrinsic}.{t}({t} %x, {t} %y, {t} {amount})",lambda a,b:a)
    # Probe instructions on a target that declares BMI2 and PCLMUL legal.
    decl.add("declare i64 @llvm.pext.i64(i64, i64)")
    defs.append("define i64 @hardware_pext(i64 %a, i64 %b) { %r = call i64 @llvm.pext.i64(i64 %a, i64 %b)\nret i64 %r }")
    return "\n".join(sorted(decl)+defs),cases


def test_bit_permutations_polynomial_and_high_multiplication(run_cli,tmp_path):
    ir,cases=bit_operation_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    for name,bits,oracle in cases:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_uint64]*2
        fn.restype=ctypes.c_uint64
        mask=(1<<bits)-1
        for a,b in [(0,0),(1,1),(mask,mask),(1<<(bits-1),3),(mask//3,mask//5)]:
            assert fn(a,b)==oracle(a,b)&mask,(name,a,b)


@pytest.mark.parametrize("cpu",["haswell","skylake-avx512"])
def test_bmi2_legal_operations(run_cli,tmp_path,cpu):
    ir,_=bit_operation_module()
    src=tmp_path/"bits.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("hardware_pext:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tpextq\t%rsi, %rdi, %rax" in body
    assert "\tretq" in body
