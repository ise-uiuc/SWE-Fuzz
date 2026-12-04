"""Common-operand integer comparisons and comparisons sharing an ABS node."""
import ctypes
import math
import struct

import pytest

from test_r1_scalar import compile_library, compare, signed


def comparison_module():
    defs, declarations, cases = [], set(), []
    for bits, n in ((32, 1), (8, 16), (16, 8), (32, 4), (32, 8), (64, 2)):
        vt = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        bt = 'i1' if n == 1 else f'<{n} x i1>'
        ot = 'i8' if n == 1 else f'<{n} x i8>'
        const = lambda k: str(k) if n == 1 else '<' + ', '.join(f'i{bits} {k}' for _ in range(n)) + '>'
        for pred in ('slt', 'sle', 'sgt', 'sge', 'ult', 'ule', 'ugt', 'uge'):
            swapped = {'lt': 'gt', 'le': 'ge', 'gt': 'lt', 'ge': 'le'}
            inv = pred[0] + swapped[pred[1:]]
            for logic in ('and', 'or'):
                for shape in ('left', 'right', 'cross_left', 'cross_right', 'unshared', 'zero', 'minusone'):
                    a, b, c, d, rp = {
                        'left': ('%c', '%a', '%c', '%b', pred),
                        'right': ('%a', '%c', '%b', '%c', pred),
                        'cross_left': ('%c', '%a', '%b', '%c', inv),
                        'cross_right': ('%a', '%c', '%c', '%b', inv),
                        'unshared': ('%a', '%b', '%c', '%d', pred),
                        'zero': ('%a', const(0), '%b', const(0), pred),
                        'minusone': ('%a', const(-1), '%b', const(-1), pred),
                    }[shape]
                    name = f'r11_cmp_{len(cases)}'
                    body = [f'%{x} = load {vt}, ptr %p{x}, align 1' for x in 'abcd']
                    body += [f'%x = icmp {pred} {vt} {a}, {b}', f'%y = icmp {rp} {vt} {c}, {d}',
                             f'%z = {logic} {bt} %x, %y', f'%r = zext {bt} %z to {ot}', f'store {ot} %r, ptr %out, align 1']
                    defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %pd, ptr %out) {{\n' + '\n'.join(body) + '\nret void\n}')
                    cases.append((name, bits, n, pred, logic, (a, b, c, d, rp), None))
        intr = f'llvm.abs.i{bits}' if n == 1 else f'llvm.abs.v{n}i{bits}'
        declarations.add(f'declare {vt} @{intr}({vt}, i1)')
        for k in (1, 3, 17, 63):
            for pred, logic in (('eq', 'or'), ('ne', 'and')):
                name = f'r11_cmp_{len(cases)}'
                body = [f'%a = load {vt}, ptr %pa, align 1', f'%ab = call {vt} @{intr}({vt} %a, i1 false)',
                        '%extra = getelementptr i8, ptr %out, i64 256', f'store {vt} %ab, ptr %extra, align 1',
                        f'%x = icmp {pred} {vt} %a, {const(k)}', f'%y = icmp {pred} {vt} %a, {const(-k)}',
                        f'%z = {logic} {bt} %x, %y', f'%r = zext {bt} %z to {ot}', f'store {ot} %r, ptr %out, align 1']
                defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %pd, ptr %out) {{\n' + '\n'.join(body) + '\nret void\n}')
                cases.append((name, bits, n, pred, logic, ('%a', const(k), '%a', const(-k), pred), k))
    return '\n'.join(sorted(declarations) + defs), cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_shared_integer_comparisons_and_live_absolute_values(run_cli, tmp_path, cpu):
    ir, cases = comparison_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu=' + cpu)
    buf = ctypes.c_ubyte * 512
    for name, bits, n, pred, logic, operands, absk in cases:
        mask = (1 << bits) - 1
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 5, None
        for seed in (-63, -17, -3, -1, 0, 1, 3, 17, 63, 1 << (bits - 1)):
            values = {f'%{x}': [(seed + j * 13 + i * 17) & mask for j in range(n)] for i, x in enumerate('abcd')}
            arrays = [buf(*b''.join(v.to_bytes(bits // 8, 'little') for v in values[f'%{x}'])) for x in 'abcd']
            a, b, c, d, rp = operands
            def val(x):
                if x.startswith('%'):
                    return values[x]
                k = int(x) if n == 1 else int(x.split(',')[0].split()[-1].rstrip('>'))
                return [k & mask] * n
            left = [compare(x, y, pred, bits) for x, y in zip(val(a), val(b))]
            right = [compare(x, y, rp, bits) for x, y in zip(val(c), val(d))]
            expected = bytearray([0xa5] * 512)
            expected[:n] = bytes(int(x and y) if logic == 'and' else int(x or y) for x, y in zip(left, right))
            if absk is not None:
                raw = b''.join((abs(signed(x, bits)) & mask).to_bytes(bits // 8, 'little') for x in values['%a'])
                expected[256:256 + len(raw)] = raw
            out = buf(*([0xa5] * 512))
            fn(*arrays, out)
            assert bytes(out) == expected, (name, seed)


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_nan_classification_logic_of_self_comparisons(run_cli, tmp_path, cpu):
    defs, cases = [], []
    for t, n in (('float', 1), ('float', 4), ('float', 8), ('float', 16), ('double', 1), ('double', 2), ('double', 4)):
        vt = t if n == 1 else f'<{n} x {t}>'
        bt = 'i1' if n == 1 else f'<{n} x i1>'
        ot = 'i8' if n == 1 else f'<{n} x i8>'
        for lp in ('ord', 'uno', 'oeq', 'une'):
            for rp in ('ord', 'uno', 'oeq', 'une'):
                for op in ('and', 'or', 'xor'):
                    name = f'r11_self_nan_{len(cases)}'
                    body = [f'%a = load {vt}, ptr %pa, align 1', f'%b = load {vt}, ptr %pb, align 1',
                            f'%x = fcmp {lp} {vt} %a, %a', f'%y = fcmp {rp} {vt} %b, %b',
                            f'%z = {op} {bt} %x, %y', f'%r = zext {bt} %z to {ot}', f'store {ot} %r, ptr %out, align 1']
                    defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n' + '\n'.join(body) + '\nret void\n}')
                    cases.append((name, t, n, lp, rp, op))
    lib = compile_library(run_cli, tmp_path, '\n'.join(defs), '-O2', '-disable-cgp', '-mcpu=' + cpu)
    buf = ctypes.c_ubyte * 256
    sample = [math.nan, 0.0, -0.0, math.inf, -math.inf, 1.0, -2.0]
    for name, t, n, lp, rp, op in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        fmt = 'f' if t == 'float' else 'd'
        for offset in range(len(sample)):
            aa = [sample[(j + offset) % len(sample)] for j in range(n)]
            bb = [sample[(j * 3 + offset + 2) % len(sample)] for j in range(n)]
            classify = lambda x, pred: math.isnan(x) if pred in ('uno', 'une') else not math.isnan(x)
            left = [classify(x, lp) for x in aa]
            right = [classify(x, rp) for x in bb]
            expected = bytes(int(x and y) if op == 'and' else int(x or y) if op == 'or' else int(x != y) for x, y in zip(left, right))
            out = buf(*([0xa5] * 256))
            fn(buf(*struct.pack('<' + fmt * n, *aa)), buf(*struct.pack('<' + fmt * n, *bb)), out)
            assert bytes(out) == expected + bytes([0xa5]) * (256 - n), (name, offset)
