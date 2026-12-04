"""Integer-to-FP bitcasts with lane-wise sign changes, including extra users."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,n in ((32,4),(32,8),(64,2),(64,4)):
        fp = 'float' if bits == 32 else 'double'
        vt = f'<{n} x {fp}>'
        for op in ('fabs','fneg'):
            for multi in (False,True):
                name = f'r7_sign_{len(cases)}'
                suff = f'v{n}f{bits}'
                decls.add(f'declare {vt} @llvm.fabs.{suff}({vt})')
                body = [f'%i = load i{n*bits}, ptr %p, align 1',f'%v = bitcast i{n*bits} %i to {vt}']
                body += [f'%r = fneg {vt} %v' if op == 'fneg' else f'%r = call {vt} @llvm.fabs.{suff}({vt} %v)',f'store {vt} %r, ptr %out, align 1']
                if multi:
                    body += [f'store {vt} %v, ptr %extra, align 1']
                defs += [f'define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\nret void\n}']
                cases.append((name,bits,n,op,multi))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_sign_changes_of_wide_integer_bitcasts(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,op,multi in cases:
        ty = ctypes.c_uint32 if bits == 32 else ctypes.c_uint64
        sign = 1 << (bits-1)
        inf = 0x7F800000 if bits == 32 else 0x7FF0000000000000
        values = [0,sign,inf,inf|sign,inf|12345,sign|123456,123456,inf|sign|54321]
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for phase in range(4):
            vv = [values[(i+phase)%len(values)] for i in range(n)]
            inp = (ty*n)(*vv)
            out,extra = (ty*(n+1))(*([99]*(n+1))),(ty*(n+1))(*([77]*(n+1)))
            fn(inp,out,extra)
            assert list(out) == [(v^sign if op == 'fneg' else v&~sign) for v in vv]+[99], name
            assert list(extra) == (vv if multi else [77]*n)+[77], name
