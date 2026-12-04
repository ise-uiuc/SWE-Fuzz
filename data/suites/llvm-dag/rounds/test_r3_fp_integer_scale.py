"""FP exponent rewrites from integer powers and constant-select arithmetic."""
import ctypes
import struct
import pytest
from test_r1_scalar import compile_library, signed
from test_r1_floating import fcompare


def scale_module():
    defs,cases=[],[]
    for t,fbits,n in (('float',32,1),('double',64,1),('float',32,4),('float',32,8),('double',64,2),('double',64,4)):
        vt=t if n==1 else f'<{n} x {t}>';bt='i1' if n==1 else f'<{n} x i1>'
        def fk(x):return str(float(x)) if n==1 else '<'+', '.join(f'{t} {float(x)}' for _ in range(n))+'>'
        def add(body,bits,oracle):
            name=f'fp_int_scale_{len(cases)}'
            defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nstore {vt} %r, ptr %out, align 1\nret void\n}}')
            cases.append((name,t,n,bits,oracle))
        for bits in (16,32,64):
            it=f'i{bits}' if n==1 else f'<{n} x i{bits}>'
            def ik(x):return str(x) if n==1 else '<'+', '.join(f'i{bits} {x}' for _ in range(n))+'>'
            for conversion in ('uitofp','sitofp'):
                for form in ('left','right','nonpower'):
                    for op in ('fmul','fdiv'):
                        for constant in (3.,-3.,1.5):
                            body=f'%x = load {it}, ptr %p, align 1\n%s = and {it} %x, {ik(7)}\n'
                            if form=='left':body+=f'%power = shl {it} {ik(1)}, %s\n'
                            elif form=='right':body+=f'%power = lshr {it} {ik(1<<(bits-2))}, %s\n'
                            else:body+=f'%power = add {it} %s, {ik(3)}\n'
                            body+=f'%f = {conversion} {it} %power to {vt}\n%r = {op} {vt} {fk(constant)}, %f'
                            def oracle(x,y,bits=bits,form=form,op=op,c=constant):
                                shift=x&7
                                v=1<<shift if form=='left' else (1<<(bits-2))>>shift if form=='right' else shift+3
                                return c*v if op=='fmul' else c/v
                            add(body,bits,oracle)
            # Signed power that cannot be proven nonnegative, and normal FP
            # constants close to exponent bounds exercise rejection branches.
            for op in ('fmul','fdiv'):
                body=f'%x = load {it}, ptr %p, align 1\n%s = and {it} %x, {ik(bits-1)}\n%power = shl {it} {ik(1)}, %s\n%f = sitofp {it} %power to {vt}\n%r = {op} {vt} {fk(3.)}, %f'
                add(body,bits,lambda x,y,bits=bits,op=op:3.*signed(1<<(x&(bits-1)),bits) if op=='fmul' else 3./signed(1<<(x&(bits-1)),bits))
        # Constants on both select arms permit folding through float binops.
        for op in ('fadd','fsub','fmul','fdiv'):
            for reverse in (False,True):
                body=f'%x = load {vt}, ptr %p, align 1\n%y = load {vt}, ptr %q, align 1\n%cmp = fcmp olt {vt} %x, %y\n%s = select {bt} %cmp, {vt} {fk(2.)}, {vt} {fk(4.)}\n'
                a,b=(fk(8.),'%s') if reverse else ('%s',fk(2.))
                body+=f'%r = {op} {vt} {a}, {b}'
                def oracle(x,y,op=op,rev=reverse):
                    v=2. if x<y else 4.;a,b=(8.,v) if rev else (v,2.)
                    return {'fadd':lambda:a+b,'fsub':lambda:a-b,'fmul':lambda:a*b,'fdiv':lambda:a/b}[op]()
                add(body,0,oracle)
        # Reassociation of the special multiply-by-two form with a variable.
        body=f'%x = load {vt}, ptr %p, align 1\n%y = load {vt}, ptr %q, align 1\n%sum = fadd reassoc {vt} %x, %x\n%r = fmul reassoc {vt} %sum, %y'
        add(body,0,lambda x,y:2*x*y)
        for pred in ('olt','ole','ogt','oge','ult','ule','ugt','uge','oeq','une'):
            for inverse in (False,True):
                a,b=(-1.,1.) if inverse else (1.,-1.)
                body=f'%x = load {vt}, ptr %p, align 1\n%cmp = fcmp nnan {pred} {vt} %x, {fk(0.)}\n%s = select {bt} %cmp, {vt} {fk(a)}, {vt} {fk(b)}\n%r = fmul nnan nsz {vt} %x, %s'
                add(body,0,lambda x,y,pred=pred,a=a,b=b:x*(a if fcompare(x,0.,pred) else b))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_integer_pow2_scaling_and_fp_select_binops(run_cli,tmp_path,options):
    ir,cases=scale_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,t,n,bits,oracle in cases:
        ft=ctypes.c_float if t=='float' else ctypes.c_double
        aty=({16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits] if bits else ft)*n
        qty=ft*n;outty=ft*n
        fn=getattr(lib,name);fn.argtypes=[ctypes.c_void_p]*3;fn.restype=None
        triples=((0,2),(1,4),(7,-2),(63,8)) if bits else ((2.,4.),(-4.,2.),(8.,-2.))
        for x,y in triples:
            xx=[x]*n;yy=[y]*n
            a,b,out=aty(*xx),qty(*yy),outty()
            fn(a,b,out)
            expected=outty(*(oracle(v,w) for v,w in zip(xx,yy)))
            assert bytes(out)==bytes(expected),(name,x,y)
