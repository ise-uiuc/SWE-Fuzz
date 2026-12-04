"""Rebuild narrow vectors from multiple uses of each wide scalar extract."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits, n in ((32, 4), (64, 2), (32, 8), (64, 4)):
        vt = f'<{n} x i{bits}>'
        for small in (8, 16, 32):
            if small >= bits:
                continue
            for form in ('aligned', 'unaligned', 'mixed', 'padding'):
                for keep in (False, True):
                    name = f'r7_rebuild_{len(cases)}'
                    shifts = list(range(0, bits, small))
                    if form == 'unaligned':
                        shifts[-1] -= 1
                    if form == 'padding':
                        shifts[-1] += 1
                    count = n*len(shifts)
                    rt = f'<{count} x i{small}>'
                    lines = [f'%v = load {vt}, ptr %p, align 1']
                    value = 'poison'
                    for j in range(n):
                        lines.append(f'%e{j} = extractelement {vt} %v, i32 {j}')
                        for k, shift in enumerate(shifts):
                            idx = j*len(shifts)+k
                            lines.append(f'%s{idx} = lshr i{bits} %e{j}, {shift}')
                            if form == 'mixed' and k == 0:
                                lines += [f'%tiny{idx} = trunc i{bits} %s{idx} to i{small//2}', f'%t{idx} = zext i{small//2} %tiny{idx} to i{small}']
                            else:
                                lines.append(f'%t{idx} = trunc i{bits} %s{idx} to i{small}')
                            lines.append(f'%b{idx} = insertelement {rt} {value}, i{small} %t{idx}, i32 {idx}')
                            value = f'%b{idx}'
                    lines.append(f'store {rt} {value}, ptr %out, align 1')
                    if keep:
                        lines += ['%more = getelementptr i8, ptr %out, i64 128', f'store {vt} %v, ptr %more, align 1']
                    lines.append('ret void')
                    definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n'+ '\n'.join(lines)+'\n}')
                    cases.append((name, bits, n, small, shifts, form, keep))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_extract_shift_truncate_rebuild(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*256
    for name, bits, n, small, shifts, form, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        for seed in (0, 181):
            data = bytes((j*29+seed+7)&255 for j in range(256))
            out = raw(*([0xcc]*256))
            expected = bytearray([0xcc]*256)
            packed = bytearray()
            for j in range(n):
                x = int.from_bytes(data[j*bits//8:(j+1)*bits//8], 'little')
                for k, shift in enumerate(shifts):
                    width = small//2 if form == 'mixed' and k == 0 else small
                    packed += ((x >> shift)&((1 << width)-1)).to_bytes(small//8, 'little')
            expected[:len(packed)] = packed
            if keep:
                expected[128:128+n*bits//8] = data[:n*bits//8]
            fn(raw(*data), out)
            assert bytes(out) == expected, (name, seed)
