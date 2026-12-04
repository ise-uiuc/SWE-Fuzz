"""Funnel OR folds and constant/overflow selects with modular oracles."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def funnel_select_module():
    decl, defs, cases = set(), [], []
    for bits, n in ((8, 1), (16, 1), (32, 1), (64, 1), (8, 16), (16, 8), (32, 4), (64, 2)):
        t = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        bt = 'i1' if n == 1 else f'<{n} x i1>'
        suffix = f'i{bits}' if n == 1 else f'v{n}i{bits}'
        mask = (1 << bits) - 1
        def k(x): return str(x) if n == 1 else '<' + ', '.join(f'i{bits} {x}' for _ in range(n)) + '>'
        def add(body, oracle):
            name = f'funnel_select_{len(cases)}'
            prefix = '\n'.join(f'%{v} = load {t}, ptr %p{v}, align 1' for v in 'abc')
            defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{prefix}\n{body}\nstore {t} %r, ptr %out, align 1\nret void\n}}')
            cases.append((name, bits, n, oracle))
        for direction in ('fshl', 'fshr'):
            decl.add(f'declare {t} @llvm.{direction}.{suffix}({t}, {t}, {t})')
            for shift_src in ('a', 'b', 'c'):
                sh = 'shl' if direction == 'fshl' else 'lshr'
                body = f'%s = and {t} %c, {k(bits - 1)}\n%f = call {t} @llvm.{direction}.{suffix}({t} %a, {t} %b, {t} %s)\n%x = {sh} {t} %{shift_src}, %s\n%r = or {t} %f, %x'
                def oracle(a,b,c,d=direction,src=shift_src,bits=bits):
                    s=c&(bits-1); v={'a':a,'b':b,'c':c}[src]
                    if d=='fshl': return (((a<<bits)|b)<<s>>bits)|(v<<s)
                    return (((a<<bits)|b)>>s)|(v>>s)
                add(body,oracle)
            # Guard failures: different shift and extra users of the funnel.
            body=f'%s = and {t} %c, {k(bits-1)}\n%u = xor {t} %s, {k(1)}\n%f = call {t} @llvm.{direction}.{suffix}({t} %a, {t} %b, {t} %s)\n%x = {sh} {t} %a, %u\n%o = or {t} %f, %x\n%r = xor {t} %o, %f'
            def extra(a,b,c,d=direction,bits=bits):
                s=c&(bits-1); u=s^1
                f=((((a<<bits)|b)<<s)>>bits) if d=='fshl' else (((a<<bits)|b)>>s)
                x=(a<<u) if d=='fshl' else (a>>u)
                return (f|x)^f
            add(body,extra)
        for s0,s1 in ((1,bits-1),(bits//2,bits//2),(3,bits-3),(1,2),(0,0)):
            body=f'%f = call {t} @llvm.fshl.{suffix}({t} %a, {t} %b, {t} {k(s0)})\n%g = call {t} @llvm.fshr.{suffix}({t} %b, {t} %c, {t} {k(s1)})\n%r = or {t} %f, %g'
            add(body,lambda a,b,c,s0=s0,s1=s1,bits=bits:((((a<<bits)|b)<<s0)>>bits)|(((b<<bits)|c)>>s1))
        for op in ('add','sub','mul','and','or','xor','shl','lshr','ashr'):
            for reverse in (False, True):
                x,y=(k(6),'%s') if reverse else ('%s',k(3))
                body=f'%cond = icmp ult {t} %a, %b\n%s = select {bt} %cond, {t} {k(1)}, {t} {k(2)}\n%r = {op} {t} {x}, {y}'
                def calc(a,b,c,op=op,rev=reverse,bits=bits):
                    s=1 if a<b else 2; x,y=(6,s) if rev else (s,3)
                    return {'add':lambda:x+y,'sub':lambda:x-y,'mul':lambda:x*y,'and':lambda:x&y,'or':lambda:x|y,'xor':lambda:x^y,'shl':lambda:x<<y,'lshr':lambda:x>>y,'ashr':lambda:signed(x,bits)>>y}[op]()
                add(body,calc)
        for op in ('and','or'):
            for reverse in (False,True):
                x,y=(k(-1),k(0)) if reverse else (k(0),k(-1))
                add(f'%cond = icmp ult {t} %a, %b\n%s = select {bt} %cond, {t} {x}, {t} {y}\n%r = {op} {t} %s, %c',lambda a,b,c,op=op,rev=reverse,mask=mask:(((mask if rev else 0) if a<b else (0 if rev else mask))&c) if op=='and' else (((mask if rev else 0) if a<b else (0 if rev else mask))|c))
        # All constant arithmetic stays defined even at narrow integer widths.
        for cst in (1,7):
            add(f'%sum = add {t} %a, {k(cst)}\n%cond = icmp ugt {t} %a, {k(mask-cst)}\n%r = select {bt} %cond, {t} {k(-1)}, {t} %sum',lambda a,b,c,cst=cst,mask=mask:min(a+cst,mask))
        if n == 1:
            decl.add(f'declare {{{t}, i1}} @llvm.usub.with.overflow.{suffix}({t}, {t})')
            for inverse in (False,True):
                x,y=('%difference','%negative') if inverse else ('%negative','%difference')
                body=f'%pair = call {{{t}, i1}} @llvm.usub.with.overflow.{suffix}({t} %a, {t} %b)\n%difference = extractvalue {{{t}, i1}} %pair, 0\n%overflow = extractvalue {{{t}, i1}} %pair, 1\n%negative = sub {t} %b, %a\n%r = select i1 %overflow, {t} {x}, {t} {y}'
                add(body,lambda a,b,c,inv=inverse:(-1 if inv else 1)*abs(a-b))
    return '\n'.join(sorted(decl)+defs), cases


@pytest.mark.parametrize('options', [('-O2','-disable-cgp'), ('-O3','-disable-cgp','-mcpu=haswell','-combiner-topological-sorting=true')])
def test_funnel_logic_and_select_constant_folds(run_cli, tmp_path, options):
    ir,cases=funnel_select_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,oracle in cases:
        ty={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        array=ty*n; mask=(1<<bits)-1
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*4; fn.restype=None
        for triple in ((0,1,0),(1,0,1),(mask,mask-1,bits-1),(1<<(bits-1),17,3),(mask//3,mask//5,bits//2)):
            aa=[(triple[0]+j*37)&mask for j in range(n)]
            bb=[(triple[1]+j*73)&mask for j in range(n)]
            cc=[(triple[2]+j*13)&mask for j in range(n)]
            a,b,c,out=array(*aa),array(*bb),array(*cc),array()
            fn(a,b,c,out)
            assert list(out)==[oracle(x,y,z)&mask for x,y,z in zip(aa,bb,cc)],(name,bits,triple)
