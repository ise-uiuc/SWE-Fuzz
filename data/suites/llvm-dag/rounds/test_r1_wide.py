import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def wide_module():
    defs,cases,declarations=[],[],set()
    def add(bits,body,oracle):
        name=f"wide{len(cases)}"
        t=f"i{bits}"
        defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n{body}\nstore {t} %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,bits,oracle))
    for bits in (65,96,128):
        t=f"i{bits}"
        for op,fn in [("add",lambda a,b:a+b),("sub",lambda a,b:a-b),("mul",lambda a,b:a*b),
                      ("and",lambda a,b:a&b),("or",lambda a,b:a|b),("xor",lambda a,b:a^b)]:
            add(bits,f"%r = {op} {t} %a, %b",fn)
            for k in (1,3,1<<63,1<<64):
                add(bits,f"%x = {op} {t} %a, {k}\n%r = {op} {t} %x, %b",lambda a,b,fn=fn,k=k:fn(fn(a,k),b))
        for shift in (1,31,63,64,bits-1):
            for op,fn in [("shl",lambda a,s:a<<s),("lshr",lambda a,s:a>>s),
                          ("ashr",lambda a,s,bits=bits:signed(a,bits)>>s)]:
                add(bits,f"%r = {op} {t} %a, {shift}",lambda a,b,fn=fn,s=shift:fn(a,s))
        for op in ("udiv","urem","sdiv","srem"):
            for divisor in (3,7,16,1<<64):
                def div(a,b,op=op,d=divisor,bits=bits):
                    if op[0]=="s":a,d=signed(a,bits),signed(d,bits)
                    q=abs(a)//abs(d)*(-1 if (a<0)!=(d<0) else 1)
                    return q if op.endswith("div") else a-q*d
                add(bits,f"%r = {op} {t} %a, {divisor}",div)
        for intrinsic in ("uadd","usub","sadd","ssub","umul","smul"):
            pair=f"{{{t}, i1}}"
            name=f"llvm.{intrinsic}.with.overflow.{t}"
            declarations.add(f"declare {pair} @{name}({t}, {t})")
            def overflow(a,b,intrinsic=intrinsic,bits=bits):
                if intrinsic[0]=="s":a,b=signed(a,bits),signed(b,bits)
                op=intrinsic[1:]
                x=a+b if op=="add" else a-b if op=="sub" else a*b
                lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if intrinsic[0]=="s" else (0,(1<<bits)-1)
                return x^(-1 if x<lo or x>hi else 0)
            add(bits,f"%pair = call {pair} @{name}({t} %a, {t} %b)\n%v = extractvalue {pair} %pair, 0\n%o = extractvalue {pair} %pair, 1\n%z = sext i1 %o to {t}\n%r = xor {t} %v, %z",overflow)
        # Wide carries and borrows with a zero-extended boolean.
        add(bits,f"%cmp = icmp ult {t} %a, %b\n%carry = zext i1 %cmp to {t}\n%sum = add {t} %a, %b\n%r = add {t} %sum, %carry",lambda a,b:a+b+int(a<b))
        add(bits,f"%cmp = icmp ult {t} %a, %b\n%carry = zext i1 %cmp to {t}\n%sub = sub {t} %a, %b\n%r = sub {t} %sub, %carry",lambda a,b:a-b-int(a<b))
        # Extracting high and low multiplication results keeps both results live.
        double=f"i{bits*2}"
        for ext in ("zext","sext"):
            add(bits,f"%aa = {ext} {t} %a to {double}\n%bb = {ext} {t} %b to {double}\n%prod = mul {double} %aa, %bb\n%hi = lshr {double} %prod, {bits}\n%lo = trunc {double} %prod to {t}\n%h = trunc {double} %hi to {t}\n%r = xor {t} %lo, %h",
                lambda a,b,bits=bits,ext=ext:((p:=(signed(a,bits)*signed(b,bits) if ext=="sext" else a*b))&((1<<bits)-1))^((p>>bits)&((1<<bits)-1)))
    return "\n".join(sorted(declarations)+defs),cases


@pytest.mark.parametrize("options",[("-O2",),("-O3","-mcpu=core2")])
def test_expanded_integer_types_carries_and_high_products(run_cli,tmp_path,options):
    ir,cases=wide_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    array=ctypes.c_ubyte*32
    for name,bits,oracle in cases:
        mask=(1<<bits)-1
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*3
        fn.restype=None
        for a,b in [(0,1),(mask,3),(1<<(bits-1),7),(mask//3,mask//7),(1<<64,(1<<63)+1)]:
            aa=array(*a.to_bytes(32,'little'))
            bb=array(*b.to_bytes(32,'little'))
            out=array()
            fn(aa,bb,out)
            assert int.from_bytes(bytes(out)[:(bits+7)//8],'little')&mask==oracle(a,b)&mask,(name,a,b)
