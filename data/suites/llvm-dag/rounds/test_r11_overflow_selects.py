"""Unsigned borrow selects and saturated conditional subtraction."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    defs,decls,cases = [],set(),[]
    for bits,n in ((8,1),(16,1),(32,1),(64,1),(8,16),(16,8),(32,4),(64,2),(8,32)):
        t = f'i{bits}' if n==1 else f'<{n} x i{bits}>'
        bt = 'i1' if n==1 else f'<{n} x i1>'
        suffix = f'i{bits}' if n==1 else f'v{n}i{bits}'
        def c(k):
            return str(k) if n==1 else '<'+', '.join(f'i{bits} {k}' for _ in range(n))+'>'
        def add(body,oracle):
            name = f'r11_borrow_{len(cases)}'
            defs.append(f'define void @{name}(ptr %pa,ptr %pb,ptr %out) {{\n%a = load {t}, ptr %pa, align 1\n%b = load {t}, ptr %pb, align 1\n{body}\nstore {t} %r, ptr %out, align 1\nret void\n}}')
            cases.append((name,bits,n,oracle))
        intr = f'llvm.usub.with.overflow.{suffix}'
        decls.add(f'declare {{{t}, {bt}}} @{intr}({t}, {t})')
        for inverse in (False,True):
            for commute in (False,True):
                for keep in (False,True):
                    a,b = ('%b','%a') if commute else ('%a','%b')
                    x,y = ('%diff','%reverse') if inverse else ('%reverse','%diff')
                    body = f'%ov = call {{{t}, {bt}}} @{intr}({t} {a}, {t} {b})\n%diff = extractvalue {{{t}, {bt}}} %ov, 0\n%borrow = extractvalue {{{t}, {bt}}} %ov, 1\n%reverse = sub {t} {b}, {a}\n%sel = select {bt} %borrow, {t} {x}, {t} {y}\n'
                    body += f'%r = add {t} %sel, %diff' if keep else f'%r = add {t} %sel, {c(0)}'
                    def oracle(a,b,inverse=inverse,commute=commute,keep=keep):
                        if commute:a,b=b,a
                        return (-abs(a-b) if inverse else abs(a-b)) + (a-b if keep else 0)
                    add(body,oracle)
        for pred in ('ult','uge'):
            for reverse in (False,True):
                for keep in (False,True):
                    a,b = ('%b','%a') if reverse else ('%a','%b')
                    tv,fv = (c(0),b) if pred=='ult' else (b,c(0))
                    body = f'%cmp = icmp {pred} {t} {a}, {b}\n%sel = select {bt} %cmp, {t} {tv}, {t} {fv}\n%sub = sub {t} {a}, %sel\n'
                    body += f'%r = xor {t} %sub, %sel' if keep else f'%r = add {t} %sub, {c(0)}'
                    def oracle(a,b,reverse=reverse,keep=keep):
                        if reverse:a,b=b,a
                        sel = b if a>=b else 0
                        return (a-sel)^sel if keep else a-sel
                    add(body,oracle)
        # Legal scalar negative-absolute-value expansion and NSW sign-mask
        # negation exercise target profitability and poison constraints.
        intrabs = f'llvm.abs.{suffix}'
        decls.add(f'declare {t} @{intrabs}({t}, i1 immarg)')
        add(f'%x = call {t} @{intrabs}({t} %a, i1 false)\n%r = sub {t} {c(0)}, %x',lambda a,b,bits=bits:-abs(signed(a,bits)))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_borrow_select_absolute_difference(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    buf = ctypes.c_ubyte*128
    for name,bits,n,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        mask = (1 << bits)-1
        for seed in (0,1 << (bits-1),mask):
            aa = [(seed+j*37)&mask for j in range(n)]
            bb = [(seed^ (mask-j*19))&mask for j in range(n)]
            pack = lambda xs:b''.join(x.to_bytes(bits//8,'little') for x in xs)
            out = buf(*([0xcd]*128))
            fn(buf(*pack(aa)),buf(*pack(bb)),out)
            expected = pack([oracle(a,b)&mask for a,b in zip(aa,bb)])
            assert bytes(out) == expected+bytes([0xcd])*(128-len(expected)),(name,seed)
