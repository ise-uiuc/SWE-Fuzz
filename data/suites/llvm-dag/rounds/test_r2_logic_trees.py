"""Exact modular arithmetic oracles for interacting combiner idioms."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed, compare


def expressions(bits):
    def op(o,*xs): return (o,*xs)
    a,b,c='a','b','c'
    add=lambda x,y:op('add',x,y)
    sub=lambda x,y:op('sub',x,y)
    neg=lambda x:sub(0,x)
    nt=lambda x:op('xor',x,-1)
    sel=lambda x,y,z:op('select',x,y,z)
    cmp=lambda p,x,y:op('icmp.'+p,x,y)
    result=[]
    for mm in ('smin','smax','umin','umax'):
        for k in (0,-1,7,-7,31):
            m=op(mm,a,k)
            result += [op('xor',m,k),neg(op(mm,a,neg(a))),sub(m,op(mm,b,k))]
        inverse={'smin':'smax','smax':'smin','umin':'umax','umax':'umin'}[mm]
        result.append(sub(op(mm,a,b),op(inverse,a,b)))
    for logic in ('and','or','xor'):
        for sh in ('shl','lshr','ashr'):
            for x,y in ((1,2),(2,1),(1,1),(bits//2,bits-1)):
                result.append(op(logic,op(sh,a,x),op(sh,b,y)))
                result.append(op(logic,op(sh,a,x),op(sh,a,y)))
                result.append(op(sh,op(logic,op(sh,a,x),b),y))
        for k in (1,7,-1,1<<(bits-1)):
            result += [op(logic,nt(op('and',a,k)),b),op(logic,nt(op('or',a,k)),b),op(logic,nt(sub(k,a)),b),op(logic,nt(add(a,-1)),b)]
        for intrinsic in ('bswap','bitreverse','rotl','rotr'):
            if intrinsic=='bswap' and bits==8: continue
            x=op(intrinsic,nt(b),3) if intrinsic in ('rotl','rotr') else op(intrinsic,nt(b))
            result.append(op(logic,a,x))
        for arith in ('add','sub'):
            result.append(op(logic,a,op(arith,nt(b),c)))
        for ext in ('sext','zext'):
            for width in (1,3,bits//2):
                result.append(op(logic,op(f'{ext}.{width}',a),op(f'{ext}.{width}',b)))
                result.append(op(logic,op(f'{ext}.{width}',op(logic,a,7)),31))
    # Rotating a single cleared bit, and the other expanded absolute-value idiom.
    amount=op('and',b,bits-1)
    result += [nt(op('shl',1,amount)),op('xor',add(a,op('ashr',a,bits-1)),op('ashr',a,bits-1)),sub(a,op('shl',b,bits-1)),sub(a,op('lshr',b,bits-1)),neg(op('and',a,1<<(bits-1)))]
    for logic in ('and','or'):
        for p,q in (('slt','sgt'),('sle','sge'),('ult','ugt'),('ule','uge')):
            for x,y,z,w in ((a,c,b,c),(c,a,c,b),(a,c,c,b),(c,a,b,c)):
                pred2=p if (x==z or y==w) else q
                boolean=op(logic,cmp(p,x,y),cmp(pred2,z,w))
                result += [op('zextbool',boolean),op('sextbool',op('boolnot',boolean)),sel(boolean,a,b)]
        for k,l in ((7,-7),(-1,-17),(-9,-1),(3,11),(3,6)):
            pred='eq' if logic=='or' else 'ne'
            boolean=op(logic,cmp(pred,a,k),cmp(pred,a,l))
            result += [op('zextbool',boolean),op('sextbool',op('boolnot',boolean))]
        # Vector SUB of SELECT -> UMIN.
        result.append(sub(a,sel(cmp('ult',a,b),0,b)))
        result.append(sub(a,sel(cmp('uge',a,b),b,0)))
    for width in (1,3,bits//2):
        for shift in (bits-width,bits-width-1):
            result.append(op(f'sext.{width}',op('lshr',a,shift)))
            result.append(op(f'sext.{width}',op('lshr',op(f'sext.{bits//2}',a),shift)))
    return result


def evaluate(e,a,b,c,bits):
    mask=(1<<bits)-1
    if isinstance(e,str): return {'a':a,'b':b,'c':c}[e]&mask
    if isinstance(e,int): return e&mask
    opcode,*args=e
    vals=[evaluate(x,a,b,c,bits) for x in args]
    x=vals[0]; y=vals[1] if len(vals)>1 else 0
    if opcode.startswith('icmp.'):
        return int(compare(x,y,opcode.split('.')[1],bits))
    if opcode=='boolnot': return int(not x)
    if opcode=='zextbool': return int(x!=0)
    if opcode=='sextbool': return -int(x!=0)&mask
    if opcode.startswith('sext.'): return signed(x,int(opcode.split('.')[1]))&mask
    if opcode.startswith('zext.'): return x&((1<<int(opcode.split('.')[1]))-1)
    if opcode=='select': return vals[1] if x else vals[2]
    if opcode in ('smin','smax','umin','umax'):
        if opcode[0]=='s': x,y=signed(x,bits),signed(y,bits)
        return (min(x,y) if opcode.endswith('min') else max(x,y))&mask
    if opcode=='bswap': return int.from_bytes(x.to_bytes(bits//8,'little'),'big')
    if opcode=='bitreverse': return int(f'{x:0{bits}b}'[::-1],2)
    if opcode=='rotl': return ((x<<(y%bits))|(x>>(bits-y%bits)))&mask
    if opcode=='rotr': return ((x>>(y%bits))|(x<<(bits-y%bits)))&mask
    if opcode=='add': r=x+y
    elif opcode=='sub': r=x-y
    elif opcode=='and': r=x&y
    elif opcode=='or': r=x|y
    elif opcode=='xor': r=x^y
    elif opcode=='shl': r=x<<y
    elif opcode=='lshr': r=x>>y
    elif opcode=='ashr': r=signed(x,bits)>>y
    else: raise ValueError(opcode)
    return r&mask


def logic_module():
    defs,cases,decl=[],[],set()
    for bits,n in ((8,1),(16,1),(32,1),(64,1),(8,16),(16,8),(32,4),(32,8),(64,2)):
        def ty(b): return f'i{b}' if n==1 else f'<{n} x i{b}>'
        t,bt,wide=ty(bits),ty(1),ty(64)
        def constant(k,b=bits): return str(k) if n==1 else '<'+', '.join(f'i{b} {k}' for _ in range(n))+'>'
        suffix=f'i{bits}' if n==1 else f'v{n}i{bits}'
        for expr in expressions(bits):
            lines,memo=[],{}
            def emit(e):
                if isinstance(e,str): return '%'+e,t
                if isinstance(e,int): return constant(e),t
                if e in memo: return memo[e]
                op,*args=e
                xs=[emit(x) for x in args]
                dst=f'%x{len(lines)}'; outty=t
                if op.startswith('icmp.'):
                    lines.append(f'{dst} = icmp {op.split(".")[1]} {t} {xs[0][0]}, {xs[1][0]}'); outty=bt
                elif op in ('zextbool','sextbool'):
                    lines.append(f'{dst} = {op[:4]} {bt} {xs[0][0]} to {t}')
                elif op=='boolnot':
                    lines.append(f'{dst} = xor {bt} {xs[0][0]}, {constant(-1,1)}'); outty=bt
                elif op.startswith(('sext.','zext.')):
                    ext,b=op.split('.'); narrow=ty(int(b))
                    lines.append(f'{dst} = trunc {t} {xs[0][0]} to {narrow}')
                    old=dst; dst=f'%x{len(lines)}'
                    lines.append(f'{dst} = {ext} {narrow} {old} to {t}')
                elif op=='select':
                    lines.append(f'{dst} = select {bt} {xs[0][0]}, {t} {xs[1][0]}, {t} {xs[2][0]}')
                elif op in ('smin','smax','umin','umax','bswap','bitreverse','rotl','rotr'):
                    intrinsic={'rotl':'fshl','rotr':'fshr'}.get(op,op)
                    operands=[xs[0],xs[0],xs[1]] if op in ('rotl','rotr') else xs
                    name=f'llvm.{intrinsic}.{suffix}'
                    decl.add(f'declare {t} @{name}('+', '.join(t for _ in operands)+')')
                    lines.append(f'{dst} = call {t} @{name}('+', '.join(f'{t} {v}' for v,_ in operands)+')')
                else:
                    outty=xs[0][1]
                    lines.append(f'{dst} = {op} {outty} {xs[0][0]}, {xs[1][0]}')
                memo[e]=dst,outty
                return dst,outty
            value,outty=emit(expr)
            name=f'logiccase{len(cases)}'
            prefix=[]
            for v in ('a','b','c'):
                prefix.append(f'%{v}wide = load {wide}, ptr %p{v}, align 1')
                prefix.append(f'%{v} = trunc {wide} %{v}wide to {t}' if bits<64 else f'%{v} = add {t} %{v}wide, {constant(0)}')
            if bits<64:
                lines.append(f'%r = zext {t} {value} to {wide}'); value='%r'
            defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n'+'\n'.join(prefix+lines)+f'\nstore {wide} {value}, ptr %out, align 1\nret void\n}}')
            cases.append((name,bits,n,expr))
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[("-O2",),("-O3","-mcpu=haswell","-combiner-topological-sorting=true")])
def test_interacting_logic_compare_minmax_and_shift_patterns(run_cli,tmp_path,options):
    ir,cases=logic_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,expr in cases:
        array=ctypes.c_uint64*n
        mask=(1<<bits)-1
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*4; fn.restype=None
        for triple in ((0,1,7),(mask,mask-1,mask//3),(1<<(bits-1),17,mask//5)):
            aa=[(triple[0]+j*71)&mask for j in range(n)]
            bb=[(triple[1]+j*133)&mask for j in range(n)]
            cc=[(triple[2]+j*257)&mask for j in range(n)]
            a,b,c,out=array(*aa),array(*bb),array(*cc),array()
            fn(a,b,c,out)
            assert list(out)==[evaluate(expr,x,y,z,bits) for x,y,z in zip(aa,bb,cc)],(name,expr,triple)
