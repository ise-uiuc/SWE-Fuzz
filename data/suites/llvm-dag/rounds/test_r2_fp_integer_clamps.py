"""Integer clamps between FP conversions, including signed-zero legality."""
import ctypes
import struct

import pytest
from test_r1_scalar import compile_library


def clamp_module():
    declarations, definitions, cases = set(), [], []
    for fp in ('float', 'double'):
        for bits in (8, 16, 32, 64):
            for n in (1, 2, 4, 8):
                ft = fp if n == 1 else f'<{n} x {fp}>'
                it = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
                suffix = f'i{bits}' if n == 1 else f'v{n}i{bits}'
                def constant(x):
                    return str(x) if n == 1 else '<' + ', '.join([f'i{bits} {x}'] * n) + '>'
                for unsigned in (False, True):
                    prefix = 'u' if unsigned else 's'
                    for op in ('min', 'max'):
                        declarations.add(f'declare {it} @llvm.{prefix}{op}.{suffix}({it}, {it})')
                    for safezero in (False, True):
                        for mode in ('plain', 'min', 'max', 'both', 'reverse', 'variable', 'inexact'):
                            if mode == 'inexact' and bits < 32:
                                continue
                            name = f'fpclamp{len(cases)}'
                            body = [f'%a = load {ft}, ptr %p, align 1',
                                    f'%i = fpto{prefix}i {ft} %a to {it}']
                            value = '%i'
                            clamps = {'plain': [], 'min': [('min', 31)], 'max': [('max', 7)],
                                      'both': [('max', 7), ('min', 31)],
                                      'reverse': [('min', 31), ('max', 7)],
                                      'variable': [('min', None)], 'inexact': [('min', 16777217)]}[mode]
                            for j, (op, k) in enumerate(clamps):
                                rhs = constant(k) if k is not None else '%limit'
                                if k is None:
                                    body.append(f'%limit = load {it}, ptr %q, align 1')
                                body.append(f'%c{j} = call {it} @llvm.{prefix}{op}.{suffix}({it} {value}, {it} {rhs})')
                                value = f'%c{j}'
                            flags = 'nsz ' if safezero else ''
                            body += [f'%r = {prefix}itofp {flags}{it} {value} to {ft}',
                                     f'store {ft} %r, ptr %out, align 1', 'ret void']
                            attr = ' "no-signed-zeros-fp-math"="true"' if safezero else ''
                            definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out){attr} {{\n' + '\n'.join(body) + '\n}')
                            cases.append((name, fp, bits, n, unsigned, safezero, clamps))
    return '\n'.join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-mcpu=haswell')])
def test_fp_conversion_clamps(run_cli, tmp_path, options):
    ir, cases = clamp_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, fp, bits, n, unsigned, safezero, clamps in cases:
        ty = ctypes.c_float if fp == 'float' else ctypes.c_double
        fmt = '<f' if fp == 'float' else '<d'
        it = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 3
        fn.restype = None
        samples = [0.0, 1.5, 6.75, 7.0, 17.875, 31.5, 63.0]
        if not unsigned:
            samples += [-1.5, -17.875, -63.0]
        if not safezero:
            samples += [-0.0]
        for offset in range(len(samples)):
            vals = [samples[(offset + j) % len(samples)] for j in range(n)]
            a, q, out = (ty * n)(*vals), (it * n)(*([19] * n)), (ty * n)()
            fn(a, q, out)
            expected = []
            for x in vals:
                v = int(x)
                for op, k in clamps:
                    v = (min if op == 'min' else max)(v, 19 if k is None else k)
                expected.append(struct.pack(fmt, float(v)))
            assert bytes(out) == b''.join(expected), (name, vals)
