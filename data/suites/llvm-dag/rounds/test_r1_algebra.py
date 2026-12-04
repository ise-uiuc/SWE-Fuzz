import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def algebra_module():
    a,b,c="a","b","c"
    def op(o,*args):return (o,*args)
    add=lambda x,y:op("add",x,y)
    sub=lambda x,y:op("sub",x,y)
    mul=lambda x,y:op("mul",x,y)
    neg=lambda x:sub(0,x)
    and_=lambda x,y:op("and",x,y)
    or_=lambda x,y:op("or",x,y)
    xor=lambda x,y:op("xor",x,y)
    sel=lambda cond,x,y:op("select",cond,x,y)
    cmp=lambda pred,x,y:op("icmp."+pred,x,y)
    exprs=[
        sub(a,sub(a,b)),sub(add(a,b),a),sub(add(a,b),b),sub(a,neg(b)),
        sub(add(a,add(b,c)),b),sub(add(a,sub(b,c)),b),sub(sub(a,sub(b,c)),c),
        sub(a,and_(a,b)),sub(a,mul(neg(b),c)),sub(sub(a,b),1),sub(a,xor(b,-1)),
        sub(sub(37,a),b),sub(sub(a,7),b),sub(a,add(b,7)),
        add(a,sub(b,add(a,c))),add(sub(a,b),sub(b,c)),add(sub(a,b),sub(c,a)),
        xor(and_(a,b),or_(a,b)),or_(and_(a,b),and_(a,c)),and_(or_(a,b),or_(a,c)),
        xor(xor(a,b),xor(a,c)),and_(xor(a,-1),xor(b,-1)),or_(xor(a,-1),xor(b,-1)),
        xor(and_(a,b),and_(a,c)),or_(and_(a,b),and_(xor(a,-1),c)),
        xor(and_(xor(a,b),c),b),and_(xor(and_(a,b),b),c),
        sub(a,mul(op("udiv",a,7),7)),sub(a,mul(op("sdiv",a,7),7)),
        sub(sel(cmp("slt",a,b),a,b),sel(cmp("slt",a,b),b,a)),
        sub(sel(cmp("ult",a,b),b,a),sel(cmp("ult",a,b),a,b)),
        sel(cmp("slt",a,0),neg(a),a),sel(cmp("slt",a,b),sub(b,a),sub(a,b)),
        sel(cmp("ult",a,b),sub(b,a),sub(a,b)),
        sel(cmp("ne",a,0),sel(cmp("ne",b,0),a,c),c),
        sel(cmp("ne",a,0),a,sel(cmp("ne",b,0),a,c)),
        sel(and_(cmp("ne",a,0),cmp("ne",b,0)),a,c),
        sel(or_(cmp("ne",a,0),cmp("ne",b,0)),a,c),
        sel(cmp("eq",sel(cmp("ult",a,b),7,9),7),b,c),
        sel(cmp("ult",a,b),add(a,c),add(b,c)),
        sel(cmp("ult",a,b),mul(a,c),mul(b,c)),
        add(sel(cmp("ne",a,0),b,0),c),mul(sel(cmp("ne",a,0),b,1),c),
    ]
    for k in (1,2,3,7,8,15,16,127,255):
        exprs.extend([
            sub(add(a,k),7),sub(k,add(a,7)),sub(sub(a,k),7),sub(sub(k,a),7),
            sel(cmp("eq",a,0),k,0),sel(cmp("eq",a,0),0,k),
            sel(cmp("ult",a,b),k,k+1),sel(cmp("ne",a,0),k,-k),
            sub(a,op("lshr",b,k%31+1)),add(a,op("sext8",b)),
            and_(op("shl",a,k%31+1),op("shl",b,k%31+1)),
            or_(op("lshr",a,k%31+1),op("lshr",b,k%31+1)),
            xor(op("ashr",a,k%31+1),op("ashr",b,k%31+1)),
            op("sext8",op("and",a,k)),op("sext8",op("or",a,k)),
            op("sext8",op("xor",a,k)),
            op("add.nuw",and_(a,255),and_(b,255)),
            op("mul.nsw",and_(a,255),k),op("sub.nuw",255,and_(a,255)),
        ])
    defs,cases=[],[]
    for bits,n in ((32,1),(64,1),(32,4),(32,8)):
        t=f"i{bits}" if n==1 else f"<{n} x i{bits}>"
        bt="i1" if n==1 else f"<{n} x i1>"
        for expr in exprs:
            lines,memo=[],{}
            def emit(e):
                if isinstance(e,str):return "%"+e,t
                if isinstance(e,int):
                    return (str(e) if n==1 else "<"+", ".join(f"i{bits} {e}" for _ in range(n))+">"),t
                if e in memo:return memo[e]
                opcode,*args=e
                vals=[emit(x) for x in args]
                dst=f"%x{len(lines)}"
                ty=t
                if opcode.startswith("icmp."):
                    pred=opcode.split('.')[1]
                    lines.append(f"{dst} = icmp {pred} {t} {vals[0][0]}, {vals[1][0]}")
                    ty=bt
                elif opcode=="select":
                    lines.append(f"{dst} = select {bt} {vals[0][0]}, {t} {vals[1][0]}, {t} {vals[2][0]}")
                elif opcode=="sext8":
                    nt="i8" if n==1 else f"<{n} x i8>"
                    lines.append(f"{dst} = trunc {t} {vals[0][0]} to {nt}")
                    dst2=f"%x{len(lines)}"
                    lines.append(f"{dst2} = sext {nt} {dst} to {t}")
                    dst=dst2
                else:
                    parts=opcode.split('.')
                    ty=vals[0][1]
                    lines.append(f"{dst} = {parts[0]} {' '.join(parts[1:])+' ' if len(parts)>1 else ''}{ty} {vals[0][0]}, {vals[1][0]}")
                memo[e]=(dst,ty)
                return dst,ty
            result,_=emit(expr)
            name=f"algebra{len(cases)}"
            if n==1:
                defs.append(f"define {t} @{name}({t} %a, {t} %b, {t} %c) {{\n"+"\n".join(lines)+f"\nret {t} {result}\n}}")
            else:
                defs.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n%a = load {t}, ptr %pa, align 1\n%b = load {t}, ptr %pb, align 1\n%c = load {t}, ptr %pc, align 1\n"+"\n".join(lines)+f"\nstore {t} {result}, ptr %out, align 1\nret void\n}}")
            cases.append((name,bits,n,expr))
    return "\n".join(defs),cases


def evaluate(e,a,b,c,bits):
    mask=(1<<bits)-1
    if isinstance(e,str):return {"a":a,"b":b,"c":c}[e]
    if isinstance(e,int):return e&mask
    opcode,*args=e
    vals=[evaluate(x,a,b,c,bits) for x in args]
    x=vals[0]
    y=vals[1] if len(vals)>1 else 0
    op=opcode.split('.')[0]
    if op=="icmp":
        p=opcode.split('.')[1]
        if p[0]=="s":x,y=signed(x,bits),signed(y,bits)
        return int({"eq":x==y,"ne":x!=y,"ult":x<y,"slt":x<y}[p])
    if op=="select":return vals[1] if x else vals[2]
    if op=="sext8":return signed(x,8)&mask
    if op=="add":z=x+y
    elif op=="sub":z=x-y
    elif op=="mul":z=x*y
    elif op=="and":z=x&y
    elif op=="or":z=x|y
    elif op=="xor":z=x^y
    elif op=="shl":z=x<<y
    elif op=="lshr":z=x>>y
    elif op=="ashr":z=signed(x,bits)>>y
    elif op=="udiv":z=x//y
    elif op=="sdiv":z=abs(signed(x,bits))//y*(-1 if signed(x,bits)<0 else 1)
    else:raise ValueError(op)
    return z&mask


@pytest.mark.parametrize("options",[("-O2",),("-O3","-mcpu=core2")])
def test_algebraic_idioms_and_nested_selects(run_cli,tmp_path,options):
    ir,cases=algebra_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,expr in cases:
        fn=getattr(lib,name)
        ty=ctypes.c_uint32 if bits==32 else ctypes.c_uint64
        mask=(1<<bits)-1
        if n==1:
            fn.argtypes=[ty]*3
            fn.restype=ty
            for a,b,c in [(0,0,0),(1,2,3),(7,15,31),(mask,mask-1,mask-3),(1<<(bits-1),7,19)]:
                assert fn(a,b,c)==evaluate(expr,a,b,c,bits),(name,a,b,c)
        else:
            array=ty*n
            aa=[(j*0x98131791)&mask for j in range(n)]
            bb=[((n-j)*0x75132117)&mask for j in range(n)]
            cc=[j*13 for j in range(n)]
            a,b,c,out=array(*aa),array(*bb),array(*cc),array()
            fn.argtypes=[ctypes.c_void_p]*4
            fn.restype=None
            fn(a,b,c,out)
            assert list(out)==[evaluate(expr,x,y,z,bits) for x,y,z in zip(aa,bb,cc)],name
