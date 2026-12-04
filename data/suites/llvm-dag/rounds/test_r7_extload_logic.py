"""Widen load/shift/logic sequences with and without additional narrow users."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits in (8, 16, 32):
        for wide in (16, 32, 64):
            if wide <= bits:
                continue
            full = (1 << bits)-1
            for shiftop in ('shl', 'lshr'):
                for logic in ('and', 'or', 'xor'):
                    for shift in (1, 3, bits-1):
                        for mode in ('one_use', 'load_use', 'shift_use', 'compare_use', 'volatile'):
                            name = f'r7_extlogic_{len(cases)}'
                            mask = full//3 if shiftop == 'lshr' else full ^ ((1 << shift)-1)
                            vol = 'volatile ' if mode == 'volatile' else ''
                            body = f'%x = load {vol}i{bits}, ptr %p, align 1\n%s = {shiftop} i{bits} %x, {shift}\n%l = {logic} i{bits} %s, {mask}\n%r = zext i{bits} %l to i{wide}\nstore i{wide} %r, ptr %out, align 1\n'
                            if mode in ('load_use', 'shift_use'):
                                val = '%x' if mode == 'load_use' else '%s'
                                body += f'%extra = getelementptr i8, ptr %out, i64 16\nstore i{bits} {val}, ptr %extra, align 1\n'
                            elif mode == 'compare_use':
                                body += f'%cmp = icmp ult i{bits} %x, 17\n%bit = zext i1 %cmp to i8\n%extra = getelementptr i8, ptr %out, i64 16\nstore i8 %bit, ptr %extra, align 1\n'
                            definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}ret void\n}}')
                            cases.append((name, bits, wide, shiftop, logic, shift, mask, mode))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_widen_logic_shifted_loads(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*32
    for name, bits, wide, shiftop, logic, shift, mask, mode in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        full = (1 << bits)-1
        for x in (0, 1, 17, full//3, full, 1 << (bits-1)):
            shifted = ((x << shift) & full) if shiftop == 'shl' else x >> shift
            result = {'and': shifted & mask, 'or': shifted | mask, 'xor': shifted ^ mask}[logic]
            expected = bytearray([0xcc]*32)
            expected[:wide//8] = result.to_bytes(wide//8, 'little')
            if mode in ('load_use', 'shift_use'):
                extra = x if mode == 'load_use' else shifted
                expected[16:16+bits//8] = extra.to_bytes(bits//8, 'little')
            elif mode == 'compare_use':
                expected[16] = int(x < 17)
            out = raw(*([0xcc]*32))
            fn(raw(*x.to_bytes(bits//8, 'little')), out)
            assert bytes(out) == expected, (name, x)
