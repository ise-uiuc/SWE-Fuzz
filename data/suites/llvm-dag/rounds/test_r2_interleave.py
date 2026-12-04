"""Fixed-vector interleaves and deinterleaves through the llc interface."""
import ctypes

import pytest
from test_r1_scalar import compile_library


def interleave_module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32, 64):
        for n in (1, 2, 3, 4, 8):
            for factor in (2, 4, 8):
                small, full = f'<{n} x i{bits}>', f'<{n * factor} x i{bits}>'
                suffix = f'v{n * factor}i{bits}'
                inter = f'llvm.vector.interleave{factor}.{suffix}'
                deinter = f'llvm.vector.deinterleave{factor}.{suffix}'
                aggregate = '{ ' + ', '.join([small] * factor) + ' }'
                declarations.add(f'declare {full} @{inter}(' + ', '.join([small] * factor) + ')')
                declarations.add(f'declare {aggregate} @{deinter}({full})')
                for mode in ('loads', 'builds', 'adjacent_splats', 'same_splat', 'same_vector', 'deinterleave', 'roundtrip'):
                    # x86 only selects forms that the combiner can reduce to
                    # ordinary build vectors. Other forms leave an unsupported
                    # VECTOR_INTERLEAVE after type legalization.
                    if n != 1 and mode not in ('builds', 'same_splat'):
                        continue
                    name = f'intercase{len(cases)}'
                    body = [f'%source = load {full}, ptr %p, align 1']
                    operands = []
                    if mode in ('deinterleave', 'roundtrip'):
                        body.append(f'%parts = call {aggregate} @{deinter}({full} %source)')
                        for k in range(factor):
                            body.append(f'%v{k} = extractvalue {aggregate} %parts, {k}')
                            operands.append(f'{small} %v{k}')
                        if mode == 'deinterleave':
                            for k in range(factor):
                                body += [f'%dest{k} = getelementptr i8, ptr %out, i64 {k * n * bits // 8}',
                                         f'store {small} %v{k}, ptr %dest{k}, align 1']
                    else:
                        for k in range(factor):
                            if mode == 'builds':
                                prev = 'poison'
                                for j in range(n):
                                    body += [f'%e{k}_{j} = extractelement {full} %source, i32 {k * n + j}',
                                             f'%a{k}_{j} = add i{bits} %e{k}_{j}, {j + 1}',
                                             f'%b{k}_{j} = insertelement {small} {prev}, i{bits} %a{k}_{j}, i32 {j}']
                                    prev = f'%b{k}_{j}'
                                operands.append(f'{small} {prev}')
                            else:
                                if mode == 'adjacent_splats':
                                    mask = [k] * n
                                elif mode == 'same_splat':
                                    mask = [0] * n
                                elif mode == 'same_vector':
                                    mask = list(range(n))
                                else:
                                    mask = list(range(k * n, (k + 1) * n))
                                body.append(f'%v{k} = shufflevector {full} %source, {full} poison, <{n} x i32> <' + ', '.join(f'i32 {x}' for x in mask) + '>')
                                operands.append(f'{small} %v{k}')
                    if mode != 'deinterleave':
                        body += [f'%r = call {full} @{inter}(' + ', '.join(operands) + ')', f'store {full} %r, ptr %out, align 1']
                    definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n' + '\n'.join(body + ['ret void']) + '\n}')
                    cases.append((name, bits, n, factor, mode))
    return '\n'.join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-mcpu=haswell')])
def test_interleave_and_deinterleave_semantics(run_cli, tmp_path, options):
    ir, cases = interleave_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, factor, mode in cases:
        ty = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        array = ty * (n * factor)
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 2
        fn.restype = None
        for seed in (0, 231):
            vals = [(seed + 37 * j) & ((1 << bits) - 1) for j in range(n * factor)]
            inp, out = array(*vals), array()
            fn(inp, out)
            if mode == 'roundtrip':
                expected = vals
            elif mode == 'deinterleave':
                expected = [vals[k + j * factor] for k in range(factor) for j in range(n)]
            elif mode == 'adjacent_splats':
                expected = vals[:factor] * n
            elif mode == 'same_splat':
                expected = [vals[0]] * (n * factor)
            elif mode == 'same_vector':
                expected = [vals[j] for j in range(n) for _ in range(factor)]
            else:
                expected = [(vals[k * n + j] + (j + 1 if mode == 'builds' else 0)) & ((1 << bits) - 1) for j in range(n) for k in range(factor)]
            assert list(out) == expected, name
            assert list(inp) == vals, name
