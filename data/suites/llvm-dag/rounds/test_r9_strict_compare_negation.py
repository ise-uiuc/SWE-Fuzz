"""Invert constrained comparisons with and without another predicate user."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for scalar,bits,n in (("float",32,1),("double",64,1),("float",32,4),("double",64,2),("float",32,8)):
        t = scalar if n==1 else f'<{n} x {scalar}>'
        bt = 'i1' if n==1 else f'<{n} x i1>'
        it = 'i32' if n==1 else f'<{n} x i32>'
        suffix = f'f{bits}' if n==1 else f'v{n}f{bits}'
        ones = 'true' if n==1 else '<'+', '.join('i1 true' for _ in range(n))+'>'
        for kind in ('fcmp','fcmps'):
            intr = f'llvm.experimental.constrained.{kind}.{suffix}'
            decls.add(f'declare {bt} @{intr}({t}, {t}, metadata, metadata)')
            for pred in ('oeq','one','olt','ole','ogt','oge','ueq','une','ult','ule','ugt','uge','ord','uno'):
                for keep in (False,True):
                    for extension in ('sext','zext'):
                        name = f'r9_strictnot_{len(cases)}'
                        body = [f'%a = load {t}, ptr %p, align 1',f'%b = load {t}, ptr %q, align 1',
                                f'%c = call {bt} @{intr}({t} %a, {t} %b, metadata !"{pred}", metadata !"fpexcept.strict")',
                                f'%not = xor {bt} %c, {ones}',f'%r = {extension} {bt} %not to {it}',f'store {it} %r, ptr %out, align 1']
                        if keep:
                            body += [f'%extra = zext {bt} %c to {it}',f'store {it} %extra, ptr %more, align 1']
                        defs.append(f'define void @{name}(ptr %p,ptr %q,ptr %out,ptr %more) strictfp {{\n'+'\n'.join(body)+'\nret void\n}')
                        cases.append((name,scalar,n,pred,keep,extension))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_inverted_strict_floating_comparisons(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    for name,scalar,n,pred,keep,extension in cases:
        ty = ctypes.c_float if scalar=='float' else ctypes.c_double
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        for seed in (-4.0,0.0,4.0):
            aa = [seed+j/2 for j in range(n)]
            bb = [seed if j%3==0 else seed-1 if j%3==1 else seed+1 for j in range(n)]
            out,more = (ctypes.c_int32*(n+1))(*([73]*(n+1))),(ctypes.c_int32*(n+1))(*([79]*(n+1)))
            fn((ty*n)(*aa),(ty*n)(*bb),out,more)
            op = pred[1:] if pred[0] in 'ou' and pred not in ('ord','uno') else pred
            expected = [int({'eq':a==b,'ne':a!=b,'lt':a<b,'le':a<=b,'gt':a>b,'ge':a>=b,'ord':True,'uno':False}[op]) for a,b in zip(aa,bb)]
            assert list(out) == [(1-x)*(-1 if extension=='sext' else 1) for x in expected]+[73],(name,seed)
            assert list(more) == (expected+[79] if keep else [79]*(n+1)),(name,seed)
