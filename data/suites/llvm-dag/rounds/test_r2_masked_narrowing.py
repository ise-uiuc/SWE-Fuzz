"""Masked truncating stores across native and expanded x86 vector types."""
import ctypes
import re

import pytest
from test_r1_scalar import compile_library


def masked_narrow_module():
    declarations, definitions, cases = set(), [], []
    for src, dst in ((16, 8), (32, 8), (32, 16), (64, 8), (64, 16), (64, 32)):
        for n in (2, 4, 8, 16, 32):
            st, dt, mt = f'<{n} x i{src}>', f'<{n} x i{dst}>', f'<{n} x i1>'
            intrinsic = f'llvm.masked.store.v{n}i{dst}.p0'
            declarations.add(f'declare void @{intrinsic}({dt}, ptr, i32, {mt})')
            for op in ('add', 'xor', 'shl'):
                for extra in (False, True):
                    name = f'maskednarrow{len(cases)}'
                    k = 3 if op == 'shl' else (1 << dst) + 1
                    const = '<' + ', '.join([f'i{src} {k}'] * n) + '>'
                    body = [f'%v = load {st}, ptr %p, align 1',
                            f'%flags = load <{n} x i8>, ptr %mask, align 1',
                            f'%active = icmp slt <{n} x i8> %flags, zeroinitializer',
                            f'%w = {op} {st} %v, {const}']
                    if extra:
                        body += [f'store {st} %w, ptr %wideout, align 1']
                    body += [f'%r = trunc {st} %w to {dt}',
                             f'call void @{intrinsic}({dt} %r, ptr %out, i32 1, {mt} %active)', 'ret void']
                    definitions.append(f'define void @{name}(ptr %p, ptr %mask, ptr %out, ptr %wideout) {{\n' + '\n'.join(body) + '\n}')
                    cases.append((name, src, dst, n, op, k, extra))
    probe = '''
declare void @llvm.masked.store.v16i8.p0(<16 x i8>, ptr, i32, <16 x i1>)
define void @masked_narrow_probe(<16 x i32> %a, ptr %p, <16 x i1> %mask) {
 %r = trunc <16 x i32> %a to <16 x i8>
 call void @llvm.masked.store.v16i8.p0(<16 x i8> %r, ptr %p, i32 1, <16 x i1> %mask)
 ret void
}
'''
    # The probe declaration is already present in the generated declarations.
    return '\n'.join(sorted(declarations) + definitions) + probe.split('\n', 2)[2], cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-mcpu=haswell')])
def test_masked_narrowing_bytes(run_cli, tmp_path, options):
    ir, cases = masked_narrow_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, src, dst, n, op, k, extra in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 4
        fn.restype = None
        for pattern in ('none', 'all', 'alternating', 'last'):
            p = bytes((j * 23 + 191) & 255 for j in range(512))
            flags = [128 if (pattern == 'all' or pattern == 'alternating' and j % 2 or pattern == 'last' and j == n - 1) else 0 for j in range(n)]
            pp = (ctypes.c_ubyte * 512)(*p)
            mm = (ctypes.c_ubyte * n)(*flags)
            out, wide = [(ctypes.c_ubyte * 512)(*([0xcc] * 512)) for _ in range(2)]
            expected, expectedwide = bytearray([0xcc] * 512), bytearray([0xcc] * 512)
            for j in range(n):
                val = int.from_bytes(p[j * src // 8:(j + 1) * src // 8], 'little')
                val = (val + k if op == 'add' else val ^ k if op == 'xor' else val << k) & ((1 << src) - 1)
                if flags[j]:
                    expected[j * dst // 8:(j + 1) * dst // 8] = (val & ((1 << dst) - 1)).to_bytes(dst // 8, 'little')
                if extra:
                    expectedwide[j * src // 8:(j + 1) * src // 8] = val.to_bytes(src // 8, 'little')
            fn(pp, mm, out, wide)
            assert bytes(out) == expected, (name, pattern)
            assert bytes(wide) == expectedwide, (name, pattern)
            assert bytes(pp) == p, name
            assert list(mm) == flags, name


@pytest.mark.parametrize('attrs', ['+avx512vl,+avx512bw', '-avx512vl,-avx512bw'])
def test_avx512_masked_truncating_store_instruction(run_cli, tmp_path, attrs):
    ir, _ = masked_narrow_module()
    src = tmp_path / 'masked-narrow.ll'
    src.write_text(ir)
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-O2', '-disable-cgp', '-mcpu=skylake-avx512',
                     f'-mattr={attrs}', str(src), '-o', '-', timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in re.findall(r'^define .*?@([A-Za-z0-9_]+)\(', ir, re.M):
        assert f'\t.type\t{name},@function' in result.stdout, name
        assert '\tretq' in result.stdout.split(name + ':', 1)[1].split('.Lfunc_end', 1)[0], name
    body = result.stdout.split('masked_narrow_probe:', 1)[1].split('.Lfunc_end', 1)[0]
    instructions = [line for line in body.splitlines() if '\tvpmovdb\t' in line]
    assert len(instructions) == 1, body
    if attrs.startswith('+'):
        assert '(%rdi)' in instructions[0] and '{%k' in instructions[0], body
    else:
        # Byte masks expand to one conditional store per lane without BW.
        assert instructions[0].strip() == 'vpmovdb\t%zmm0, %xmm0', body
        stores = re.findall(r'\tvpextrb\t\$(\d+), %xmm0, (\d*\(%rdi\))', body)
        assert stores == [(str(j), (str(j) if j else '') + '(%rdi)') for j in range(16)], body
