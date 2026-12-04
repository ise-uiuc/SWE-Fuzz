"""Promoted i1 reductions retain the sign of true masks."""
import ctypes
import re

import pytest

from test_r1_scalar import compile_library, signed


def mask_module():
    decl, definitions, cases = set(), [], []
    for bits, n in ((8, 16), (16, 8), (32, 16)):
        ty, boolean, wide = f'<{n} x i{bits}>', f'<{n} x i1>', f'<{n} x i32>'
        intrinsic = f'llvm.vector.partial.reduce.add.v4i32.v{n}i32'
        decl.add(f'declare <4 x i32> @{intrinsic}(<4 x i32>, {wide})')
        for extension in ('sext', 'zext'):
            for negate in (False, True):
                for masked in (False, True):
                    name = f'mask_sum_{len(cases)}'
                    lines = [f'%a = load {ty}, ptr %p, align 1',
                             f'%b = load {ty}, ptr %q, align 1',
                             '%acc = load <4 x i32>, ptr %accp, align 1',
                             f'%cmp = icmp slt {ty} %a, zeroinitializer',
                             f'%ext = {extension} {boolean} %cmp to {wide}']
                    value = '%ext'
                    if negate:
                        lines.append(f'%neg = sub {wide} zeroinitializer, {value}')
                        value = '%neg'
                    if masked:
                        lines.extend([f'%pred = icmp ne {ty} %b, zeroinitializer',
                                      f'%sel = select {boolean} %pred, {wide} {value}, {wide} zeroinitializer'])
                        value = '%sel'
                    lines.extend([f'%r = call <4 x i32> @{intrinsic}(<4 x i32> %acc, {wide} {value})',
                                  'store <4 x i32> %r, ptr %out, align 1', 'ret void'])
                    definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %accp, ptr %out) {{\n' + '\n'.join(lines) + '\n}')
                    cases.append((name, bits, n, extension, negate, masked))
    return '\n'.join(sorted(decl) + definitions), cases


def test_signed_and_unsigned_boolean_reduction_values(run_cli, tmp_path):
    ir, cases = mask_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp')
    acc_type = ctypes.c_uint32 * 4
    for name, bits, n, extension, negate, masked in cases:
        array = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32}[bits] * n
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 4
        fn.restype = None
        for seed in range(4):
            aa = [((1 << (bits - 1)) if (j + seed) % 3 == 0 else 7) for j in range(n)]
            bb = [0 if (j + seed) % 5 == 0 else 1 for j in range(n)]
            cc = [0, 1, 0x80000000, 0xffffffff]
            a, b, acc, out = array(*aa), array(*bb), acc_type(*cc), acc_type()
            fn(a, b, acc, out)
            factor = (-1 if extension == 'sext' else 1) * (-1 if negate else 1)
            values = [factor if signed(aa[j], bits) < 0 and (not masked or bb[j]) else 0 for j in range(n)]
            assert list(out) == [(cc[j] + sum(values[j::4])) & 0xffffffff for j in range(4)], name


@pytest.mark.parametrize('features', ['+avxvnniint8', '+avx512vnni,+avxvnniint8'])
def test_i1_masks_with_signed_byte_dot_product_instructions(run_cli, tmp_path, features):
    ir, cases = mask_module()
    src, asm = tmp_path / 'masks.ll', tmp_path / 'masks.s'
    src.write_text(ir)
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-O2', '-disable-cgp',
                     '-mcpu=haswell', f'-mattr={features}', str(src), '-o', str(asm))
    assert result.exit_code == 0, result.stderr
    text = asm.read_text()
    assert len(re.findall(r'\bretq\b', text)) == len(cases)
    for name, *_ in cases:
        assert f'\t.type\t{name},@function' in text
    assert re.search(r'\bvpdpbssd\b', text), text
