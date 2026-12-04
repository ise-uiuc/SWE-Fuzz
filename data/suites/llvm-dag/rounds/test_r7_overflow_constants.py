"""Constant, one-bit, and range-restricted overflow intrinsics."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def module():
    definitions, declarations, cases = [], set(), []
    for bits in (1, 2, 7, 8, 16, 32, 64):
        vt = f'i{bits}'
        full = (1 << bits)-1
        for sign in ('u', 's'):
            for op in ('add', 'sub', 'mul'):
                intr = f'llvm.{sign}{op}.with.overflow.i{bits}'
                declarations.add(f'declare {{{vt}, i1}} @{intr}({vt}, {vt})')
                for mode in ('variable', 'masked', 'constant_pair', 'left_constant', 'right_constant'):
                    for k in sorted({0, 1, 2 & full, full, full//2}):
                        name = f'r7_overflow_{len(cases)}'
                        body = f'%a0 = trunc i64 %av to {vt}\n%b0 = trunc i64 %bv to {vt}\n' if bits < 64 else '%a0 = add i64 %av, 0\n%b0 = add i64 %bv, 0\n'
                        left, right = '%a0', '%b0'
                        if mode == 'masked':
                            bound = full >> 2
                            body += f'%a = and {vt} %a0, {bound}\n%b = and {vt} %b0, {bound}\n'
                            left, right = '%a', '%b'
                        elif mode == 'constant_pair':
                            left, right = str(k), str(full)
                        elif mode == 'left_constant':
                            left = str(k)
                        elif mode == 'right_constant':
                            right = str(k)
                        body += f'%pair = call {{{vt}, i1}} @{intr}({vt} {left}, {vt} {right})\n%x = extractvalue {{{vt}, i1}} %pair, 0\n%o = extractvalue {{{vt}, i1}} %pair, 1\n'
                        body += f'%r = zext {vt} %x to i64\n' if bits < 64 else '%r = add i64 %x, 0\n'
                        body += '%flag = zext i1 %o to i8\nstore i64 %r, ptr %out, align 1\n%fp = getelementptr i8, ptr %out, i64 8\nstore i8 %flag, ptr %fp, align 1\nret void'
                        definitions.append(f'define void @{name}(i64 %av, i64 %bv, ptr %out) {{\n{body}\n}}')
                        cases.append((name, bits, sign, op, mode, k))
    return '\n'.join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_overflow_intrinsic_constants_and_tiny_widths(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*16
    for name, bits, sign, op, mode, k in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint64, ctypes.c_uint64, ctypes.c_void_p]
        fn.restype = None
        full = (1 << bits)-1
        for av, bv in ((0, 0), (1, 2), (full, full), (1 << (bits-1), 3), (full//3, full//5)):
            a, b = av & full, bv & full
            if mode == 'masked':
                a &= full >> 2
                b &= full >> 2
            elif mode == 'constant_pair':
                a, b = k, full
            elif mode == 'left_constant':
                a = k
            elif mode == 'right_constant':
                b = k
            if sign == 's':
                a, b = signed(a, bits), signed(b, bits)
            x = {'add': a+b, 'sub': a-b, 'mul': a*b}[op]
            low, high = (-(1 << (bits-1)), (1 << (bits-1))-1) if sign == 's' else (0, full)
            expected = (x & full).to_bytes(8, 'little')+bytes([int(x < low or x > high)])+bytes([0xcc]*7)
            out = raw(*([0xcc]*16))
            fn(av, bv, out)
            assert bytes(out) == expected, (name, av, bv)
