"""Reduction reassociation and extension commuting with exact results."""
import ctypes
import functools
import operator
import pytest
from test_r1_scalar import compile_library, signed


def reduction_module():
    decl,defs,cases=set(),[],[]
    functions={'add':operator.add,'mul':operator.mul,'and':operator.and_,'or':operator.or_,'xor':operator.xor,'smin':min,'smax':max,'umin':min,'umax':max}
    def add(body,n,bits,oracle):
        name=f'reduction{len(cases)}'
        defs.append(f'define i64 @{name}(ptr %pa, ptr %pb, i64 %c) {{\n{body}\nret i64 %r\n}}')
        cases.append((name,n,bits,oracle))
    for bits in (8,16,32,64):
        t=f'i{bits}'; mask=(1<<bits)-1
        for n in (1,3,4,8):
            v=f'<{n} x {t}>'
            prefix=f'%a = load {v}, ptr %pa, align 1\n%b = load {v}, ptr %pb, align 1\n'
            for op in functions:
                intr=f'llvm.vector.reduce.{op}.v{n}i{bits}'
                decl.add(f'declare {t} @{intr}({v})')
                fn=functions[op]
                def red(xs,fn=fn,op=op,bits=bits):
                    if op in ('smin','smax'): xs=[signed(x,bits) for x in xs]
                    return functools.reduce(fn,xs)&((1<<bits)-1)
                tail='%r = zext '+t+' %result to i64' if bits<64 else '%r = add i64 %result, 0'
                basic=prefix+f'%x = call {t} @{intr}({v} %a)\n%y = call {t} @{intr}({v} %b)\n'
                for pattern in ('direct','chain_left','chain_right','two_chains'):
                    scalarop=op if op in ('add','mul','and','or','xor') else 'add'
                    scalarfn=functions[scalarop]
                    if pattern=='direct':
                        body=basic+f'%result = {scalarop} {t} %x, %y\n'+tail
                    elif pattern=='chain_left':
                        body=basic+f'%z = {scalarop} {t} %x, 3\n%result = {scalarop} {t} %y, %z\n'+tail
                    elif pattern=='chain_right':
                        body=basic+f'%z = {scalarop} {t} %y, 3\n%result = {scalarop} {t} %z, %x\n'+tail
                    else:
                        body=basic+f'%z = {scalarop} {t} %x, 3\n%w = {scalarop} {t} %y, 5\n%result = {scalarop} {t} %z, %w\n'+tail
                    def oracle(a,b,red=red,fn=scalarfn,pattern=pattern):
                        x,y=red(a),red(b)
                        if pattern=='direct': return fn(x,y)
                        if pattern=='chain_left': return fn(y,fn(x,3))
                        if pattern=='chain_right': return fn(fn(y,3),x)
                        return fn(fn(x,3),fn(y,5))
                    add(body,n,bits,lambda a,b,oracle=oracle,mask=mask:oracle(a,b)&mask)
                if op in ('and','or','xor') and bits<64:
                    for extension in ('sext','zext'):
                        w=f'<{n} x i64>'; wideintr=f'llvm.vector.reduce.{op}.v{n}i64'
                        decl.add(f'declare i64 @{wideintr}({w})')
                        add(prefix+f'%w = {extension} {v} %a to {w}\n%r = call i64 @{wideintr}({w} %w)',n,bits,lambda a,b,red=red,bits=bits,extension=extension:signed(red(a),bits) if extension=='sext' else red(a))
                # Inserts into neutral-element vectors should reduce at the
                # narrow width. Use the intrinsic's fixed-vector interface.
                if op in ('and','or') and n in (4,8):
                    full=f'<{n*2} x {t}>'; insert=f'llvm.vector.insert.v{n*2}i{bits}.v{n}i{bits}'
                    fullintr=f'llvm.vector.reduce.{op}.v{n*2}i{bits}'
                    decl.add(f'declare {full} @{insert}({full}, {v}, i64 immarg)')
                    decl.add(f'declare {t} @{fullintr}({full})')
                    neutral='zeroinitializer' if op=='or' else '<'+', '.join(f'{t} -1' for _ in range(n*2))+'>'
                    for idx in (0,n):
                        body=prefix+f'%ins = call {full} @{insert}({full} {neutral}, {v} %a, i64 {idx})\n%result = call {t} @{fullintr}({full} %ins)\n'+tail
                        add(body,n,bits,lambda a,b,red=red:red(a))
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[("-O2",),("-O3","-mcpu=haswell")])
def test_integer_reduction_chains_and_neutral_subvectors(run_cli,tmp_path,options):
    ir,cases=reduction_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,n,bits,oracle in cases:
        ty={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        array=ty*n; mask=(1<<bits)-1
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64]; fn.restype=ctypes.c_uint64
        for seed in (0,mask):
            a=[(seed+j*19)&mask for j in range(n)]; b=[(seed-j*71)&mask for j in range(n)]
            aa,bb=array(*a),array(*b)
            assert fn(aa,bb,7)==oracle(a,b)&((1<<64)-1),(name,a,b)
