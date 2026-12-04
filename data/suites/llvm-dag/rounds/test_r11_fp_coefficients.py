"""Repeated FP sums with coefficient folds and independently live products."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module():
    defs,cases = [],[]
    for scalar,n in (('float',1),('double',1),('float',4),('double',2),('float',8),('double',4)):
        t = scalar if n==1 else f'<{n} x {scalar}>'
        def c(k):
            return str(float(k)) if n==1 else '<'+', '.join(f'{scalar} {float(k)}' for _ in range(n))+'>'
        for k in (-2,0.5,3,7):
            for form in ('once','twice','triple','quad','other'):
                for reverse in (False,True):
                    for keep in (False,True):
                        name = f'r11_fpcoeff_{len(cases)}'
                        body = [f'%a = load {t},ptr %pa,align 1',f'%b = load {t},ptr %pb,align 1',f'%mul = fmul {t} %a,{c(k)}']
                        if form=='once':x,y='%mul','%a'; coefficient=k+1
                        elif form=='twice':
                            body.append(f'%sum = fadd {t} %a,%a')
                            x,y='%mul','%sum';coefficient=k+2
                        elif form=='triple':
                            body.append(f'%sum = fadd {t} %a,%a')
                            x,y='%a','%sum';coefficient=3
                        elif form=='quad':
                            body.append(f'%sum = fadd {t} %a,%a')
                            x,y='%sum','%sum';coefficient=4
                        else:x,y='%mul','%b';coefficient=k
                        if reverse:x,y=y,x
                        body.append(f'%r = fadd reassoc nsz {t} {x},{y}')
                        body.append(f'store {t} %r,ptr %out,align 1')
                        if keep:
                            body += [f'%ep = getelementptr i8,ptr %out,i64 64',f'store {t} %mul,ptr %ep,align 1']
                        defs.append(f'define void @{name}(ptr %pa,ptr %pb,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                        cases.append((name,scalar,n,k,coefficient,form,keep))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_fp_coefficient_sums_and_shared_products(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*128
    for name,scalar,n,k,coefficient,form,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fmt = 'f' if scalar=='float' else 'd'
        for seed in (0.5,-4.0):
            aa = [seed+j/4 for j in range(n)]
            bb = [8.0-j/2 for j in range(n)]
            pack = lambda xs:struct.pack('<'+fmt*n,*xs)
            out = buf(*([0xa5]*128))
            fn(buf(*pack(aa)),buf(*pack(bb)),out)
            expected = bytearray([0xa5]*128)
            data = pack([a*coefficient+(b if form=='other' else 0) for a,b in zip(aa,bb)])
            expected[:len(data)] = data
            if keep:expected[64:64+len(data)] = pack([a*k for a in aa])
            # nsz permits either sign for a zero result; numeric values remain exact.
            assert struct.unpack('<'+fmt*n,bytes(out)[:len(data)]) == tuple(a*coefficient+(b if form=='other' else 0) for a,b in zip(aa,bb)),(name,seed)
            assert bytes(out)[len(data):] == bytes(expected)[len(data):],(name,seed)
