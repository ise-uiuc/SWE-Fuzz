"""NaN/Infinity and largest-finite-value folds for all FP min/max opcodes."""
import ctypes
import math
import struct
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    constants = [('qnan','0x7FF8000000000000',math.nan),
                 ('snan','0x7FF0000020000000',math.nan),
                 ('pinf','0x7FF0000000000000',math.inf),
                 ('ninf','0xFFF0000000000000',-math.inf)]
    for t,n in (('float',1),('double',1),('float',4),('double',2),('float',8)):
        vt = t if n == 1 else f'<{n} x {t}>'
        suffix = 'f32' if t == 'float' else 'f64'
        if n > 1:
            suffix = f'v{n}'+suffix
        limit = struct.unpack('<f' if t == 'float' else '<d', bytes.fromhex('ffff7f7f' if t == 'float' else 'ffffffffffffef7f'))[0]
        bighex = '0x47EFFFFFE0000000' if t == 'float' else '0x7FEFFFFFFFFFFFFF'
        smallhex = '0xC7EFFFFFE0000000' if t == 'float' else '0xFFEFFFFFFFFFFFFF'
        for op in ('minnum','maxnum','minimum','maximum','minimumnum','maximumnum'):
            declarations.add(f'declare {vt} @llvm.{op}.{suffix}({vt}, {vt})')
            for kind,literal,value in constants+[('largest',bighex,limit),('smallest',smallhex,-limit)]:
                for flags in ('','ninf ','nnan ninf '):
                    if not math.isfinite(value) and flags:
                        continue
                    for reverse in (False,True):
                        name = f'r7_minmax_{len(cases)}'
                        c = literal if n == 1 else '<'+', '.join(f'{t} {literal}' for _ in range(n))+'>'
                        a,b = (c,'%x') if reverse else ('%x',c)
                        body = f'%x = load {vt}, ptr %p, align 1\n%r = call {flags}{vt} @llvm.{op}.{suffix}({vt} {a}, {vt} {b})\nstore {vt} %r, ptr %out, align 1\nret void'
                        definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}\n}}')
                        cases.append((name,t,n,op,kind,value,flags))
    return '\n'.join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize('options', [('-O2','-disable-cgp'), ('-O3','-disable-cgp','-mcpu=haswell')])
def test_fp_minmax_nan_and_extreme_constants(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,t,n,op,kind,c,flags in cases:
        ty = ctypes.c_float if t == 'float' else ctypes.c_double
        vec = ty*n
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        for x in (-17.,-0.5,0.5,17.):
            inp,out = vec(*([x]*n)),vec()
            fn(inp,out)
            if math.isnan(c):
                nan_result = op in ('minimum','maximum') or kind == 'snan' and op in ('minnum','maxnum')
                if nan_result:
                    assert [math.isnan(v) for v in out] == [True]*n, name
                else:
                    assert list(out) == [x]*n, name
            else:
                value = min(x,c) if op.startswith('min') else max(x,c)
                assert list(out) == [value]*n, (name,x)
