"""Uniform shuffle binops and binops of vectors with constant tail subvectors."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits, n in ((8,16), (16,8), (32,4), (64,2), (32,8), (64,4)):
        vt = f'<{n} x i{bits}>'
        wide = f'<{2*n} x i{bits}>'
        full = (1 << bits)-1
        def mask(xs):
            return '<'+', '.join(f'i32 {j}' for j in xs)+'>'
        def const(values):
            return '<'+', '.join(f'i{bits} {x}' for x in values)+'>'
        for op in ('add', 'sub', 'mul', 'and', 'or', 'xor'):
            for index in (0, n//2, n-1):
                for form in ('right_constant', 'left_constant', 'same_splats', 'different_splats', 'permutation'):
                    name = f'r7_shufop_{len(cases)}'
                    order = [(j+index)%n for j in range(n)] if form == 'permutation' else [index]*n
                    order_b = [((index+1)%n)]*n if form == 'different_splats' else order
                    body = f'%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n%x = shufflevector {vt} %a, {vt} poison, <{n} x i32> {mask(order)}\n%y = shufflevector {vt} %b, {vt} poison, <{n} x i32> {mask(order_b)}\n'
                    x, y = (const([7]*n), '%x') if form == 'left_constant' else ('%x', const([7]*n)) if form == 'right_constant' else ('%x', '%y')
                    body += f'%r = {op} {vt} {x}, {y}\nstore {vt} %r, ptr %out, align 1\nret void'
                    definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}')
                    cases.append((name,bits,n,op,form,order,order_b,None))
            for k0,k1 in ((0,0), (7,13), (full,7)):
                for reverse in (False,True):
                    name = f'r7_shufop_{len(cases)}'
                    body = f'%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n%x = shufflevector {vt} %a, {vt} {const([k0]*n)}, <{2*n} x i32> {mask(range(2*n))}\n%y = shufflevector {vt} %b, {vt} {const([k1]*n)}, <{2*n} x i32> {mask(range(2*n))}\n'
                    x,y = ('%y','%x') if reverse else ('%x','%y')
                    body += f'%r = {op} {wide} {x}, {y}\nstore {wide} %r, ptr %out, align 1\nret void'
                    definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}')
                    cases.append((name,bits,n,op,'concat',[],[],(k0,k1,reverse)))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_splat_shuffle_and_constant_tail_arithmetic(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*128
    for name,bits,n,op,form,order,order_b,tail in cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        full = (1 << bits)-1
        for seed in (0,177):
            p = bytes((j*19+seed+7)&255 for j in range(128))
            q = bytes((j*31+seed+131)&255 for j in range(128))
            a = [int.from_bytes(p[j*bits//8:(j+1)*bits//8],'little') for j in range(n)]
            b = [int.from_bytes(q[j*bits//8:(j+1)*bits//8],'little') for j in range(n)]
            if form == 'concat':
                k0,k1,reverse = tail
                a += [k0]*n
                b += [k1]*n
                if reverse:
                    a,b = b,a
            else:
                a,b = [a[j] for j in order],[b[j] for j in order_b]
                if form == 'left_constant':
                    a,b = [7]*n,a
                elif form == 'right_constant':
                    b = [7]*n
            values = [({'add':x+y,'sub':x-y,'mul':x*y,'and':x&y,'or':x|y,'xor':x^y}[op])&full for x,y in zip(a,b)]
            expected = b''.join(x.to_bytes(bits//8,'little') for x in values)
            out = raw(*([0xcc]*128))
            fn(raw(*p),raw(*q),out)
            assert bytes(out) == expected+bytes([0xcc]*(128-len(expected))), (name,seed)
