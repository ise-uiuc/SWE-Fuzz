"""Equality of masked/shifted pieces and rotations of the same operand."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for bits, n in ((16, 1), (32, 1), (64, 1), (16, 8), (32, 4), (64, 2), (32, 8)):
        vt = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        bt = 'i1' if n == 1 else f'<{n} x i1>'
        rt = 'i8' if n == 1 else f'<{n} x i8>'
        suffix = f'i{bits}' if n == 1 else f'v{n}i{bits}'
        def c(k):
            return str(k) if n == 1 else '<'+', '.join(f'i{bits} {k}' for _ in range(n))+'>'
        for op in ('shl', 'lshr', 'fshl', 'fshr'):
            if op.startswith('f'):
                declarations.add(f'declare {vt} @llvm.{op}.{suffix}({vt}, {vt}, {vt})')
            for shift in sorted({1, 3, bits//4, bits//2, bits-1}):
                for mask_ok in (True, False):
                    for swap in (False, True):
                        for pred in ('eq', 'ne'):
                            name = f'r7_piece_{len(cases)}'
                            mask = ((1 << bits)-1) ^ ((1 << shift)-1) if op == 'shl' else (1 << (bits-shift))-1
                            if not mask_ok:
                                mask ^= 1 << (bits//2)
                            if op.startswith('f'):
                                body = f'%a = load {vt}, ptr %p, align 1\n%s = call {vt} @llvm.{op}.{suffix}({vt} %a, {vt} %a, {vt} {c(shift)})\n'
                                lhs = '%a'
                            else:
                                body = f'%a = load {vt}, ptr %p, align 1\n%s = {op} {vt} %a, {c(shift)}\n%m = and {vt} %a, {c(mask)}\n'
                                lhs = '%m'
                            x, y = ('%s', lhs) if swap else (lhs, '%s')
                            body += f'%cmp = icmp {pred} {vt} {x}, {y}\n%r = zext {bt} %cmp to {rt}\nstore {rt} %r, ptr %out, align 1\nret void'
                            definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}\n}}')
                            cases.append((name, bits, n, op, shift, mask, pred))
    return '\n'.join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_masked_shift_and_rotation_equalities(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*64
    for name, bits, n, op, shift, mask, pred in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        full = (1 << bits)-1
        for x in (0, full, full//3, full//15, 1 << (bits-1), 0x718395C4 & full):
            values = [x]*n
            data = b''.join(v.to_bytes(bits//8, 'little') for v in values)
            out = raw(*([0xcc]*64))
            fn(raw(*data), out)
            if op == 'shl':
                equal = (x & mask) == ((x << shift) & full)
            elif op == 'lshr':
                equal = (x & mask) == (x >> shift)
            elif op == 'fshl':
                equal = x == (((x << shift) | (x >> (bits-shift))) & full)
            else:
                equal = x == (((x >> shift) | (x << (bits-shift))) & full)
            expected = int(equal if pred == 'eq' else not equal)
            assert bytes(out) == bytes([expected]*n)+bytes([0xcc]*(64-n)), (name, x)
