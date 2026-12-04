"""Load/clear/insert/store byte replacements and the narrowing rejection paths."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits in (16, 32, 64):
        full = (1 << bits)-1
        for count in range(1, bits//8):
            for offset in range(bits//8-count+1):
                for form in ('replace', 'extra_bit', 'broken_mask', 'different_pointer', 'extra_chain', 'volatile'):
                    mask = ((1 << (count*8))-1) << (offset*8)
                    clear = full ^ mask
                    if form == 'broken_mask':
                        clear ^= 1 << (offset*8+3)
                    name = f'r7_replace_{len(cases)}'
                    vol = 'volatile ' if form == 'volatile' else ''
                    lp = '%q' if form == 'different_pointer' else '%p'
                    body = f'%old = load {vol}i{bits}, ptr {lp}, align 1\n%keep = and i{bits} %old, {clear}\n%x = trunc i64 %value to i{bits}\n' if bits < 64 else f'%old = load {vol}i64, ptr {lp}, align 1\n%keep = and i64 %old, {clear}\n%x = add i64 %value, 0\n'
                    insert_mask = mask | (1 << ((offset*8+count*8) % bits)) if form == 'extra_bit' else mask
                    body += f'%insert = and i{bits} %x, {insert_mask}\n%r = or i{bits} %keep, %insert\n'
                    if form == 'extra_chain':
                        body += '%side = getelementptr i8, ptr %p, i64 32\nstore i8 91, ptr %side, align 1\n'
                    body += f'store {vol}i{bits} %r, ptr %p, align 1\nret void'
                    definitions.append(f'define void @{name}(ptr %p, ptr %q, i64 %value) {{\n{body}\n}}')
                    cases.append((name, bits, clear, insert_mask, form))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'),
    ('-O3', '-disable-cgp', '-mcpu=haswell', '-combiner-reduce-load-op-store-width-force-narrowing-profitable'),
    ('-O2', '-disable-cgp', '-combiner-shrink-load-replace-store-with-store=false')])
def test_byte_replacement_memory_semantics(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte*64
    for name, bits, clear, mask, form in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64]
        fn.restype = None
        for value in (0, 0xFEDCBA9876543210, 0xFFFFFFFFFFFFFFFF):
            p = bytearray((j*19+37)&255 for j in range(64))
            q = bytes((j*31+129)&255 for j in range(64))
            pp, qq = array(*p), array(*q)
            old = int.from_bytes((q if form == 'different_pointer' else p)[:bits//8], 'little')
            p[:bits//8] = ((old & clear) | (value & mask)).to_bytes(bits//8, 'little')
            if form == 'extra_chain':
                p[32] = 91
            fn(pp, qq, value)
            assert bytes(pp) == p, (name, value)
            assert bytes(qq) == q, name
