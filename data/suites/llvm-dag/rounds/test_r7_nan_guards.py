"""Defined NaN guards around otherwise-poison floating-to-integer casts."""
import ctypes
import math
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for fp, bits, n in [('float',32,1),('double',64,1),('float',32,4),('double',32,4),('double',64,2),('float',32,8)]:
        ft = fp if n == 1 else f'<{n} x {fp}>'
        it = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        ct = 'i1' if n == 1 else f'<{n} x i1>'
        def const(t,v):
            return v if n == 1 else '<'+', '.join(f'{t} {v}' for _ in range(n))+'>'
        for op in ('fptosi','fptoui'):
            for pred in ('uno','ord'):
                for style in ('plain','mask','commuted','other','multiuse','nonzero'):
                    name = f'r7_nan_{len(cases)}'
                    body = [f'%x = load {ft}, ptr %p, align 1', f'%y = load {ft}, ptr %q, align 1',f'%m = load {it}, ptr %mask, align 1']
                    cmpval = '1.0' if style == 'nonzero' else '0.0'
                    body += [f'%c = fcmp {pred} {ft} %x, {const(fp,cmpval)}', f'%i = {op} {ft} '+('%y' if style == 'other' else '%x')+f' to {it}']
                    val = '%i'
                    if style in ('mask','commuted'):
                        a,b = ('%m','%i') if style == 'commuted' else ('%i','%m')
                        body += [f'%masked = and {it} {a}, {b}']
                        val = '%masked'
                    a,b = ('zeroinitializer',val) if pred == 'uno' else (val,'zeroinitializer')
                    body += [f'%r = select {ct} %c, {it} {a}, {it} {b}', f'store {it} %r, ptr %out, align 1']
                    if style == 'multiuse':
                        bt = 'i8' if n == 1 else f'<{n} x i8>'
                        body += [f'%flag = zext {ct} %c to {bt}', f'store {bt} %flag, ptr %flagout, align 1']
                    body += ['ret void']
                    definitions += [f'define void @{name}(ptr %p, ptr %q, ptr %mask, ptr %out, ptr %flagout) {{\n'+'\n'.join(body)+'\n}']
                    cases += [(name,fp,bits,n,pred,style)]
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_nan_guarded_conversions(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,fp,bits,n,pred,style in cases:
        fty = ctypes.c_float if fp == 'float' else ctypes.c_double
        ity = ctypes.c_uint32 if bits == 32 else ctypes.c_uint64
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*5
        fn.restype = None
        for base in (0.0,15.75,1023.25,math.nan):
            values = [base if i % 2 == 0 else 31.5 for i in range(n)]
            x = (fty*n)(*values)
            y = (fty*n)(*([87.75]*n))
            masks = [(0xABCDE0123456789 >> (i*3)) & ((1<<bits)-1) for i in range(n)]
            m = (ity*n)(*masks)
            out = (ity*(n+1))(*([0x5555]*(n+1)))
            flags = (ctypes.c_uint8*(n+1))(*([93]*(n+1)))
            fn(x,y,m,out,flags)
            expected = []
            for i,v in enumerate(values):
                r = 0 if math.isnan(v) else int(87.75 if style == 'other' else v)
                if style in ('mask','commuted'):
                    r &= masks[i]
                expected.append(r)
            assert list(out) == expected+[0x5555], (name,base)
            ef = [int(math.isnan(v) if pred == 'uno' else not math.isnan(v)) for v in values] if style == 'multiuse' else [93]*n
            assert list(flags) == ef+[93], (name,base)
