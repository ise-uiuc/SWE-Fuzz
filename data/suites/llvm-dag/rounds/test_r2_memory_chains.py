"""Aliasing metadata, dying stack stores and consecutive masked stores."""
import ctypes

import pytest
from test_r1_scalar import compile_library


def aligned_bytes(values):
    backing = ctypes.create_string_buffer(len(values) + 63)
    ptr = (ctypes.addressof(backing) + 63) & ~63
    view = (ctypes.c_ubyte * len(values)).from_address(ptr)
    view[:] = values
    return backing, view


def memory_chain_module():
    definitions, cases = [], []
    for mode in ('plain', 'noalias', 'invariant', 'tbaa', 'scopes', 'volatile', 'atomic', 'nontemporal'):
        for poff in (0, 8, 24):
            for qoff in (0, 8, 24):
                for dynamic in (False, True):
                    name = f'aliascase{len(cases)}'
                    attr = ' noalias' if mode == 'noalias' else ''
                    body = [f'%pb = getelementptr i8, ptr %p, i64 {poff}',
                            f'%qb = getelementptr i8, ptr %q, i64 {qoff}']
                    if dynamic:
                        body += ['%offset = shl i64 %index, 3', '%lp = getelementptr i8, ptr %pb, i64 %offset']
                    else:
                        body += ['%lp = getelementptr i8, ptr %pb, i64 0']
                    pmd = {'invariant': ', !invariant.load !5', 'tbaa': ', !tbaa !3', 'scopes': ', !alias.scope !9'}.get(mode, '')
                    qmd = {'tbaa': ', !tbaa !4', 'scopes': ', !noalias !9', 'nontemporal': ', !nontemporal !6'}.get(mode, '')
                    if mode == 'atomic':
                        body += ['%first = load atomic i64, ptr %lp monotonic, align 8',
                                 'store atomic i64 %x, ptr %qb monotonic, align 8',
                                 '%second = load atomic i64, ptr %lp monotonic, align 8']
                    else:
                        vol = 'volatile ' if mode == 'volatile' else ''
                        body += [f'%first = load {vol}i64, ptr %lp, align 8{pmd}',
                                 f'store {vol}i64 %x, ptr %qb, align 8{qmd}',
                                 f'%second = load {vol}i64, ptr %lp, align 8{pmd}']
                    body += ['%r = xor i64 %first, %second', 'ret i64 %r']
                    definitions.append(f'define i64 @{name}(ptr{attr} align 64 %p, ptr{attr} align 64 %q, i64 %x, i64 %index) {{\n' + '\n'.join(body) + '\n}')
                    cases.append((name, mode, poff, qoff, dynamic))
    # The volatile reads retain the stack objects; the final ordinary stores
    # can still be removed when their lifetimes end.
    for kind in ('ordinary', 'volatile', 'atomic'):
        for order in (False, True):
            for restart in (False, True):
                name = f'lifecase{kind}{int(order)}{int(restart)}'
                body = ['%a = alloca [4 x i64], align 32', '%b = alloca [4 x i64], align 32',
                        'call void @llvm.lifetime.start.p0(ptr %a)', 'call void @llvm.lifetime.start.p0(ptr %b)',
                        'store i64 %x, ptr %a, align 32', 'store i64 37, ptr %b, align 32',
                        '%v = load volatile i64, ptr %a, align 32', '%w = load volatile i64, ptr %b, align 32']
                for obj in ('a', 'b'):
                    for off in (0, 8, 16, 24):
                        ptr = f'%{obj}{off}'
                        body.append(f'{ptr} = getelementptr i8, ptr %{obj}, i64 {off}')
                        if kind == 'atomic':
                            body.append(f'store atomic i64 %x, ptr {ptr} unordered, align 8')
                        else:
                            body.append(f'store {"volatile " if kind == "volatile" else ""}i64 %x, ptr {ptr}, align 8')
                if restart:
                    body += ['call void @llvm.lifetime.end.p0(ptr %b)', 'call void @llvm.lifetime.start.p0(ptr %b)', 'store i64 91, ptr %b, align 32']
                body += [f'call void @llvm.lifetime.end.p0(ptr %{obj})' for obj in (('a', 'b') if order else ('b', 'a'))]
                body += ['%r = add i64 %v, %w', 'store i64 %r, ptr %out, align 1', 'ret i64 %r']
                definitions.append(f'define i64 @{name}(i64 %x, ptr %out) {{\n' + '\n'.join(body) + '\n}')
    metadata = '''
declare void @llvm.lifetime.start.p0(ptr)
declare void @llvm.lifetime.end.p0(ptr)
!0 = !{!"test root"}
!1 = !{!"integer", !0, i64 0}
!2 = !{!"floating", !0, i64 0}
!3 = !{!1, !1, i64 0}
!4 = !{!2, !2, i64 0}
!5 = !{}
!6 = !{i32 1}
!7 = distinct !{!7, i1 false, !"domain"}
!8 = distinct !{!8, !7, !"scope"}
!9 = !{!8}
'''
    return metadata + '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp', '-combiner-global-alias-analysis', '-combiner-use-tbaa'),
                                   ('-O3', '-combiner-global-alias-analysis=false', '-combiner-use-tbaa=false')])
def test_alias_metadata_and_lifetime_chains(run_cli, tmp_path, options):
    ir, cases = memory_chain_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    x = 0x123456789abcdef0
    for name, mode, poff, qoff, dynamic in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint64]
        fn.restype = ctypes.c_uint64
        for alias in ((False, True) if mode in ('plain', 'volatile', 'atomic', 'nontemporal') else (False,)):
            for index in (0, 1, 3):
                p = bytearray((j * 17 + 3) & 255 for j in range(512))
                q = p if alias else bytearray((j * 29 + 7) & 255 for j in range(512))
                pb, pp = aligned_bytes(p)
                qb, qq = (pb, pp) if alias else aligned_bytes(q)
                off = poff + (index * 8 if dynamic else 0)
                first = int.from_bytes(p[off:off + 8], 'little')
                q[qoff:qoff + 8] = x.to_bytes(8, 'little')
                second = int.from_bytes(p[off:off + 8], 'little')
                assert fn(pp, qq, x, index) == first ^ second, (name, alias, index)
                assert bytes(pp) == p, name
                assert bytes(qq) == q, name
    for kind in ('ordinary', 'volatile', 'atomic'):
        for order in (False, True):
            for restart in (False, True):
                name = f'lifecase{kind}{int(order)}{int(restart)}'
                fn = getattr(lib, name)
                fn.argtypes = [ctypes.c_uint64, ctypes.c_void_p]
                fn.restype = ctypes.c_uint64
                for val in (0, x, (1 << 64) - 1):
                    out = (ctypes.c_ubyte * 16)(*([0xcc] * 16))
                    expected = (val + 37) & ((1 << 64) - 1)
                    assert fn(val, out) == expected, name
                    assert bytes(out) == expected.to_bytes(8, 'little') + bytes([0xcc] * 8), name


def masked_chain_module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32, 64):
        for n in (4, 8, 16):
            vt, maskt = f'<{n} x i{bits}>', f'<{n} x i1>'
            intrinsic = f'llvm.masked.store.v{n}i{bits}.p0'
            declarations.add(f'declare void @{intrinsic}({vt}, ptr, i32, {maskt})')
            def mask(k):
                return '<' + ', '.join('i1 true' if j < k else 'i1 false' for j in range(n)) + '>'
            for count in (0, 1, 2, 3, n // 2, n):
                for second in ('same', 'inverse', 'all', 'zero'):
                    for offset in (0, bits * n // 16):
                        name = f'maskchain{len(cases)}'
                        body = [f'%v = load {vt}, ptr %p, align 1',
                                f'%w = add {vt} %v, <' + ', '.join(f'i{bits} 1' for _ in range(n)) + '>',
                                f'%dest = getelementptr i8, ptr %q, i64 {offset}',
                                f'call void @{intrinsic}({vt} %v, ptr %q, i32 1, {maskt} {mask(count)})']
                        secondmask = mask(count) if second == 'same' else mask(n if second == 'all' else 0)
                        if second == 'inverse':
                            secondmask = '<' + ', '.join('i1 false' if j < count else 'i1 true' for j in range(n)) + '>'
                        body += [f'call void @{intrinsic}({vt} %w, ptr %dest, i32 1, {maskt} {secondmask})', 'ret void']
                        definitions.append(f'define void @{name}(ptr %p, ptr %q) {{\n' + '\n'.join(body) + '\n}')
                        cases.append((name, bits, n, count, second, offset))
    return '\n'.join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-mcpu=haswell')])
def test_consecutive_masked_stores(run_cli, tmp_path, options):
    ir, cases = masked_chain_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, count, second, offset in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 2
        fn.restype = None
        size = bits // 8
        for seed in (0, 255):
            p = bytes((j * 13 + seed) & 255 for j in range(512))
            q = bytearray([0xcc] * 512)
            pp, qq = (ctypes.c_ubyte * 512)(*p), (ctypes.c_ubyte * 512)(*q)
            for j in range(count):
                q[j * size:(j + 1) * size] = p[j * size:(j + 1) * size]
            for j in range(n):
                active = j < count if second == 'same' else j >= count if second == 'inverse' else second == 'all'
                if active:
                    val = (int.from_bytes(p[j * size:(j + 1) * size], 'little') + 1) & ((1 << bits) - 1)
                    q[offset + j * size:offset + (j + 1) * size] = val.to_bytes(size, 'little')
            fn(pp, qq)
            assert bytes(qq) == q, name
            assert bytes(pp) == p, name
