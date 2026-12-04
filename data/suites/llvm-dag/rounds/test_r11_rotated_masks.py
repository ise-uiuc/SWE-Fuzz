"""Negated rotations feeding masks, plus negated boolean extensions."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,n in ((8,1),(16,1),(32,1),(64,1),(8,16),(16,8),(32,4),(64,2),(32,8)):
        t = f'i{bits}' if n==1 else f'<{n} x i{bits}>'
        bt = 'i1' if n==1 else f'<{n} x i1>'
        suffix = f'i{bits}' if n==1 else f'v{n}i{bits}'
        full = (1 << bits)-1
        def c(k):
            return str(k) if n==1 else '<'+', '.join(f'i{bits} {k}' for _ in range(n))+'>'
        def add(body,oracle,keep=False):
            name = f'r11_rotate_{len(cases)}'
            prefix = '\n'.join(f'%{v} = load {t}, ptr %p{v}, align 1' for v in 'abc')
            tail = f'store {t} %r, ptr %out, align 1'
            if keep:
                tail += f'\n%ep = getelementptr i8, ptr %out, i64 64\nstore {t} %not, ptr %ep, align 1'
            defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{prefix}\n{body}\n{tail}\nret void\n}}')
            cases.append((name,bits,n,oracle,keep))
        for direction in ('fshl','fshr'):
            decls.add(f'declare {t} @llvm.{direction}.{suffix}({t},{t},{t})')
            for variable in (False,True):
                for keep in (False,True):
                    amount = '%c' if variable else c(3)
                    body = f'%not = xor {t} %b, {c(-1)}\n%rot = call {t} @llvm.{direction}.{suffix}({t} %not, {t} %not, {t} {amount})\n%r = and {t} %a, %rot'
                    def oracle(a,b,c,direction=direction,variable=variable,bits=bits,full=full):
                        k = c%bits if variable else 3
                        x = b^full
                        rot = ((x << k)|(x >> ((bits-k)%bits))) if direction=='fshl' else ((x >> k)|(x << ((bits-k)%bits)))
                        return a&rot
                    add(body,oracle,keep)
        for op in ('add','sub'):
            for keep in (False,True):
                body = f'%not = xor {t} %b, {c(-1)}\n%x = {op} {t} %not, %c\n%r = and {t} %a, %x'
                add(body,lambda a,b,c,op=op,full=full:a&((b^full)+c if op=='add' else (b^full)-c),keep)
        for extension in ('sext','zext'):
            for keep in (False,True):
                body = f'%cmp = icmp ult {t} %a, %b\n%not = {extension} {bt} %cmp to {t}\n%neg = sub {t} {c(0)}, %not\n%r = and {t} %neg, {c(1)}'
                # Store this intermediate as well when it has another user.
                name = f'r11_rotate_{len(cases)}'
                prefix = '\n'.join(f'%{v} = load {t}, ptr %p{v}, align 1' for v in 'abc')
                tail = f'store {t} %r, ptr %out, align 1'
                if keep:tail += f'\n%ep = getelementptr i8, ptr %out, i64 64\nstore {t} %not, ptr %ep, align 1'
                defs.append(f'define void @{name}(ptr %pa,ptr %pb,ptr %pc,ptr %out) {{\n{prefix}\n{body}\n{tail}\nret void\n}}')
                cases.append((name,bits,n,lambda a,b,c:int(a<b),extension if keep else False))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_rotated_not_masks_and_boolean_negation(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*160
    for name,bits,n,oracle,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        mask = (1 << bits)-1
        for seed in (0,mask):
            aa = [(seed+j*37)&mask for j in range(n)]
            bb = [(seed^ (mask-j*17))&mask for j in range(n)]
            cc = [(j*13+1)&mask for j in range(n)]
            pack = lambda xs:b''.join((x&mask).to_bytes(bits//8,'little') for x in xs)
            out = buf(*([0xa5]*160))
            fn(buf(*pack(aa)),buf(*pack(bb)),buf(*pack(cc)),out)
            expected = bytearray([0xa5]*160)
            data = pack([oracle(a,b,c) for a,b,c in zip(aa,bb,cc)])
            expected[:len(data)] = data
            if keep:
                vals = [int(a<b)*(-1 if keep=='sext' else 1) for a,b in zip(aa,bb)] if isinstance(keep,str) else [b^mask for b in bb]
                expected[64:64+len(data)] = pack(vals)
            assert bytes(out) == expected,(name,seed)
