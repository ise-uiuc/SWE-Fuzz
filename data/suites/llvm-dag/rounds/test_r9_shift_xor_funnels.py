"""Funnel shifts encoded using complemented counts and a one-bit pre-shift."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,cases = [],[]
    for bits,n in ((16,1),(32,1),(64,1),(16,8),(32,4),(64,2),(32,8),(64,4)):
        t = f"i{bits}" if n==1 else f"<{n} x i{bits}>"
        def c(x):
            return str(x) if n==1 else '<'+', '.join(f'i{bits} {x}' for _ in range(n))+'>'
        for form in ('right_half','left_half','left_double'):
            for logic in ('or','add','xor'):
                for keep in (False,True):
                    name = f'r9_xorfunnel_{len(cases)}'
                    body = [f'%a = load {t}, ptr %p, align 1',f'%b = load {t}, ptr %q, align 1',f'%s0 = load {t}, ptr %amt, align 1',f'%s = and {t} %s0, {c(bits-1)}',f'%neg = xor {t} %s, {c(bits-1)}']
                    if form=='right_half':
                        body += [f'%pre = lshr {t} %b, {c(1)}',f'%l = shl {t} %a, %s',f'%r = lshr {t} %pre, %neg']
                    else:
                        body += [f'%pre = '+(f'add {t} %a, %a' if form=='left_double' else f'shl {t} %a, {c(1)}'),f'%l = shl {t} %pre, %neg',f'%r = lshr {t} %b, %s']
                    body += [f'%v = {logic} {t} %l, %r',f'store {t} %v, ptr %out, align 1']
                    if keep:
                        body += [f'store {t} %pre, ptr %extra, align 1']
                    defs.append(f'define void @{name}(ptr %p,ptr %q,ptr %amt,ptr %out,ptr %extra) {{\n'+'\n'.join(body)+'\nret void\n}')
                    cases.append((name,bits,n,form,logic,keep))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_funnels_with_xor_complemented_shift_counts(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    for name,bits,n,form,logic,keep in cases:
        ty = {16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        vec,mask = ty*n,(1 << bits)-1
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        for shift in (0,1,bits//2,bits-1):
            aa = [(mask//3+29*j)&mask for j in range(n)]
            bb = [(mask-17*j)&mask for j in range(n)]
            ss = [(shift+j)&(bits-1) for j in range(n)]
            out,extra = vec(),vec(*([71]*n))
            fn(vec(*aa),vec(*bb),vec(*ss),out,extra)
            expected,pre = [],[]
            for a,b,s in zip(aa,bb,ss):
                p = b>>1 if form=='right_half' else (a<<1)&mask
                l,r = ((a<<s)&mask,p>>(bits-1-s)) if form=='right_half' else ((p<<(bits-1-s))&mask,b>>s)
                expected.append({'or':l|r,'xor':l^r,'add':l+r}[logic]&mask)
                pre.append(p)
            assert list(out) == expected,(name,shift)
            assert list(extra) == (pre if keep else [71]*n),(name,shift)
