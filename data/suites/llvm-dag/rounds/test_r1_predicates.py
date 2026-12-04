import ctypes

import pytest

from test_r1_scalar import compile_library, compare


def predicate_module():
    definitions,cases=[],[]
    def add(bits,body,oracle):
        name=f"pred{len(cases)}"
        t=f"i{bits}"
        prefix=f"%a = trunc i64 %aa to {t}\n%b = trunc i64 %bb to {t}\n%c = trunc i64 %cc to {t}\n" if bits<64 else "%a = add i64 %aa, 0\n%b = add i64 %bb, 0\n%c = add i64 %cc, 0\n"
        definitions.append(f"define i64 @{name}(i64 %aa, i64 %bb, i64 %cc) {{\n{prefix}{body}\nret i64 %r\n}}")
        cases.append((name,bits,oracle))
    for bits in (7,13,24,32,64):
        t=f"i{bits}"
        mask=(1<<bits)-1
        for logic in ("and","or","xor"):
            for p in ("eq","ne","slt","sgt","ult","ugt","sle","sge","ule","uge"):
                for c0,c1,shared in [(0,0,False),(mask,mask,False),(0,mask,True),(3,7,True),(16,17,True)]:
                    lhs="%a"
                    rhs="%a" if shared else "%b"
                    body=f"%x = icmp {p} {t} {lhs}, {c0}\n%y = icmp {p} {t} {rhs}, {c1}\n%z = {logic} i1 %x, %y\n%r = zext i1 %z to i64"
                    def oracle(a,b,c,p=p,c0=c0,c1=c1,shared=shared,logic=logic,bits=bits):
                        x,y=compare(a,c0,p,bits),compare(a if shared else b,c1,p,bits)
                        return int(x&y if logic=="and" else x|y if logic=="or" else x^y)
                    add(bits,body,oracle)
                # Compares sharing a variable RHS.
                body=f"%x = icmp {p} {t} %a, %c\n%y = icmp {p} {t} %b, %c\n%z = {logic} i1 %x, %y\n%r = zext i1 %z to i64"
                add(bits,body,lambda a,b,c,p=p,bits=bits,logic=logic:int((x:=compare(a,c,p,bits))&(y:=compare(b,c,p,bits)) if logic=="and" else (x:=compare(a,c,p,bits))|(y:=compare(b,c,p,bits)) if logic=="or" else compare(a,c,p,bits)^compare(b,c,p,bits)))
            for p in ("eq","ne"):
                body=f"%ma = and {t} %a, 8\n%mb = and {t} %a, 32\n%x = icmp {p} {t} %ma, 0\n%y = icmp {p} {t} %mb, 0\n%z = {logic} i1 %x, %y\n%r = zext i1 %z to i64"
                def bitcompare(a,b,c,p=p,logic=logic):
                    x=(a&8)==0 if p=="eq" else (a&8)!=0
                    y=(a&32)==0 if p=="eq" else (a&32)!=0
                    return int(x&y if logic=="and" else x|y if logic=="or" else x^y)
                add(bits,body,bitcompare)
        for narrow in (1,8,16):
            if narrow>=bits:continue
            for op,fn in [("add",lambda a,k:a+k),("sub",lambda a,k:a-k),("mul",lambda a,k:a*k),
                          ("and",lambda a,k:a&k),("or",lambda a,k:a|k),("xor",lambda a,k:a^k)]:
                for operand in ("7","%a"):
                    add(bits,f"%x = {op} {t} %a, {operand}\n%z = trunc {t} %x to i{narrow}\n%r = zext i{narrow} %z to i64",
                        lambda a,b,c,fn=fn,operand=operand,n=narrow:fn(a,a if operand=="%a" else 7)&((1<<n)-1))
            add(bits,f"%cmp = icmp slt {t} %a, %b\n%x = select i1 %cmp, {t} %a, {t} %c\n%z = trunc {t} %x to i{narrow}\n%r = zext i{narrow} %z to i64",
                lambda a,b,c,bits=bits,n=narrow:(a if compare(a,b,'slt',bits) else c)&((1<<n)-1))
        # Branching conditions must also reach BRCOND combines.
        name=f"pred{len(cases)}"
        definitions.append(f"define i64 @{name}(i64 %aa, i64 %bb, i64 %cc) {{\n%x = icmp ult i64 %aa, %bb\n%y = icmp eq i64 %cc, 0\n%z = and i1 %x, %y\nbr i1 %z, label %yes, label %no\nyes:\nret i64 37\nno:\nret i64 91\n}}")
        cases.append((name,bits,lambda a,b,c:37 if a<b and c==0 else 91))
    return "\n".join(definitions),cases


@pytest.mark.parametrize("options", [("-O2",),("-O3","-mcpu=core2")])
def test_combined_predicates_and_narrowing(run_cli,tmp_path,options):
    ir,cases=predicate_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,oracle in cases:
        mask=(1<<bits)-1
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_uint64]*3
        fn.restype=ctypes.c_uint64
        for a,b,c in [(0,0,0),(1,2,0),(8,32,3),(mask,mask-1,7),(mask//3,mask//7,mask//5)]:
            assert fn(a,b,c)==oracle(a,b,c),(name,a,b,c)
