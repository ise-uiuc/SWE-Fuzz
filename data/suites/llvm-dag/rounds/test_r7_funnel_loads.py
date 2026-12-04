"""Funnel-shift byte windows from adjacent loads and nested identity folds."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for bits in (16, 32, 64):
        vt = f'i{bits}'
        size = bits//8
        for op in ('fshl', 'fshr'):
            declarations.add(f'declare {vt} @llvm.{op}.i{bits}({vt}, {vt}, {vt})')
        for direction in ('fshl', 'fshr'):
            for shift in sorted({1, 8, bits//2, bits-8, bits+8}):
                for offset in (0, size, size+1):
                    for reverse in (False, True):
                        for mode in ('ordinary', 'volatile', 'multiuse'):
                            name = f'r7_funnel_load_{len(cases)}'
                            vol = 'volatile ' if mode == 'volatile' else ''
                            a, b = ('%lo', '%hi') if reverse else ('%hi', '%lo')
                            body = f'%hp = getelementptr i8, ptr %p, i64 {offset}\n%lo = load {vol}{vt}, ptr %p, align 1\n%hi = load {vol}{vt}, ptr %hp, align 1\n%r = call {vt} @llvm.{direction}.i{bits}({vt} {a}, {vt} {b}, {vt} {shift})\nstore {vt} %r, ptr %out, align 1\n'
                            if mode == 'multiuse':
                                body += f'%q0 = getelementptr i8, ptr %out, i64 16\n%q1 = getelementptr i8, ptr %out, i64 32\nstore {vt} %lo, ptr %q0, align 1\nstore {vt} %hi, ptr %q1, align 1\n'
                            definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}ret void\n}}')
                            cases.append((name, bits, direction, shift, offset, reverse, mode, None))
            for shift in (1, bits//2, bits-1):
                for left in ('lshr', 'fshr', 'fshl'):
                    for right in ('shl', 'fshl', 'fshr'):
                        name = f'r7_funnel_load_{len(cases)}'
                        # For fshl outer: a contributes x >> s; b contributes x << (BW-s).
                        s0, s1 = (shift, bits-shift) if direction == 'fshl' else (bits-shift, shift)
                        body = f'%x = load {vt}, ptr %p, align 1\n%qp = getelementptr i8, ptr %p, i64 16\n%y = load {vt}, ptr %qp, align 1\n'
                        if left == 'lshr':
                            body += f'%a = lshr {vt} %x, {s0}\n'
                        else:
                            s = s0 if left == 'fshr' else s1
                            body += f'%a = call {vt} @llvm.{left}.i{bits}({vt} %y, {vt} %x, {vt} {s})\n'
                        if right == 'shl':
                            body += f'%b = shl {vt} %x, {s1}\n'
                        else:
                            s = s1 if right == 'fshl' else s0
                            body += f'%b = call {vt} @llvm.{right}.i{bits}({vt} %x, {vt} %y, {vt} {s})\n'
                        body += f'%r = call {vt} @llvm.{direction}.i{bits}({vt} %a, {vt} %b, {vt} {shift})\nstore {vt} %r, ptr %out, align 1\nret void'
                        definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}\n}}')
                        cases.append((name, bits, direction, shift, 0, False, 'identity', True))
    return '\n'.join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_funnel_byte_windows_and_nested_identities(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*64
    for name, bits, direction, shift, offset, reverse, mode, identity in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        for seed in (0, 173):
            data = bytes((j*29+seed+7)&255 for j in range(64))
            lo = int.from_bytes(data[:bits//8], 'little')
            hi = int.from_bytes(data[offset:offset+bits//8], 'little')
            a, b = (lo, hi) if reverse else (hi, lo)
            s = shift % bits
            value = lo if identity else (((a << s) | (b >> (bits-s))) if direction == 'fshl' else ((a << (bits-s)) | (b >> s)))
            expected = bytearray([0xcc]*64)
            expected[:bits//8] = (value&((1 << bits)-1)).to_bytes(bits//8, 'little')
            if mode == 'multiuse':
                expected[16:16+bits//8] = lo.to_bytes(bits//8, 'little')
                expected[32:32+bits//8] = hi.to_bytes(bits//8, 'little')
            out = raw(*([0xcc]*64))
            fn(raw(*data), out)
            assert bytes(out) == expected, (name, seed)
