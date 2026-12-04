"""Complementary shift amounts with added constants, masks, and multiple users."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits, n in ((16, 1), (32, 1), (64, 1), (16, 8), (32, 4), (64, 2), (32, 8)):
        vt = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        def c(x):
            return str(x) if n == 1 else '<'+', '.join(f'i{bits} {x}' for _ in range(n))+'>'
        for offset in (1, 2, 3):
            for form in ('complement', 'masked', 'mismatch', 'variable_constant', 'multiuse'):
                for logic in ('or', 'add', 'xor'):
                    for reverse in (False, True):
                        name = f'r7_rotsub_{len(cases)}'
                        body = f'%a = load {vt}, ptr %p, align 1\n%s0 = load {vt}, ptr %q, align 1\n%s = and {vt} %s0, {c(bits//4-1)}\n%pos = add {vt} %s, {c(offset)}\n'
                        k = bits-offset-(1 if form == 'mismatch' else 0)
                        if form == 'variable_constant':
                            # Unknown in the DAG; runtime supplies the matching constant.
                            body += f'%k = load volatile {vt}, ptr %pk, align 1\n%neg0 = sub {vt} %k, %s\n'
                        else:
                            body += f'%neg0 = sub {vt} {c(k)}, %s\n'
                        body += f'%neg = and {vt} %neg0, {c(bits-1)}\n' if form == 'masked' else f'%neg = add {vt} %neg0, {c(0)}\n'
                        ls, rs = ('%neg', '%pos') if reverse else ('%pos', '%neg')
                        body += f'%l = shl {vt} %a, {ls}\n%r = lshr {vt} %a, {rs}\n%v = {logic} {vt} %l, %r\nstore {vt} %v, ptr %out, align 1\n'
                        if form == 'multiuse':
                            body += f'%more = getelementptr i8, ptr %out, i64 64\nstore {vt} %neg, ptr %more, align 1\n'
                        definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %pk, ptr %out) {{\n{body}ret void\n}}')
                        cases.append((name, bits, n, offset, form, logic, reverse, k))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_rotates_with_affine_shift_amounts(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*128
    for name, bits, n, offset, form, logic, reverse, k in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4
        fn.restype = None
        full = (1 << bits)-1
        for x, amount in ((0, 0), (full, 1), (full//3, bits//4-1), (0x789ABCDEF1234567 & full, 2)):
            s = amount & (bits//4-1)
            pos, neg = s+offset, k-s
            ls, rs = (neg, pos) if reverse else (pos, neg)
            l, r = (x << ls)&full, x >> rs
            v = {'or': l | r, 'add': (l+r)&full, 'xor': l ^ r}[logic]
            expected = bytearray([0xcc]*128)
            packed = v.to_bytes(bits//8, 'little')*n
            expected[:len(packed)] = packed
            if form == 'multiuse':
                expected[64:64+bits*n//8] = neg.to_bytes(bits//8, 'little')*n
            out = raw(*([0xcc]*128))
            fn(raw(*(x.to_bytes(bits//8, 'little')*n)), raw(*(amount.to_bytes(bits//8, 'little')*n)), raw(*(k.to_bytes(bits//8, 'little')*n)), out)
            assert bytes(out) == expected, (name, amount)
