"""Concatenated interleaves of consecutive, reversed, and separated loads."""
import ctypes
import pytest
from test_r1_scalar import compile_library
from test_r2_memory_chains import aligned_bytes


def module():
    definitions, cases = [], []
    for bits, n in ((8, 16), (16, 8), (32, 4), (64, 2), (32, 8), (64, 4)):
        vt, rt = f'<{n} x i{bits}>', f'<{2*n} x i{bits}>'
        size = n*bits//8
        for off in (0, size, size+bits//8, size*2):
            for reverse in (False, True):
                for volatile in (False, True):
                    for align in (1, 16):
                        if off % align:
                            continue
                        name = f'r7_concat_{len(cases)}'
                        m0 = [v for j in range(n//2) for v in (j, j+n)]
                        m1 = [v for j in range(n//2, n) for v in (j, j+n)]
                        def mask(xs):
                            return '<'+', '.join(f'i32 {j}' for j in xs)+'>'
                        x, y = ('%b', '%a') if reverse else ('%a', '%b')
                        vol = 'volatile ' if volatile else ''
                        body = f'%bp = getelementptr i8, ptr %p, i64 {off}\n%a = load {vol}{vt}, ptr %p, align {align}\n%b = load {vol}{vt}, ptr %bp, align {align}\n%lo = shufflevector {vt} {x}, {vt} {y}, <{n} x i32> {mask(m0)}\n%hi = shufflevector {vt} {x}, {vt} {y}, <{n} x i32> {mask(m1)}\n%r = shufflevector {vt} %lo, {vt} %hi, <{2*n} x i32> {mask(range(2*n))}\nstore {rt} %r, ptr %out, align 1\nret void'
                        definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}\n}}')
                        cases.append((name, bits, n, off, reverse))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_concat_shuffles_of_paired_loads(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*256
    for name, bits, n, off, reverse in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        data = bytes((j*29+131)&255 for j in range(256))
        backing, p = aligned_bytes(data)
        out = raw(*([0xcc]*256))
        size = bits//8
        a = [data[j*size:(j+1)*size] for j in range(n)]
        b = [data[off+j*size:off+(j+1)*size] for j in range(n)]
        if reverse:
            a, b = b, a
        expected = b''.join(x+y for x, y in zip(a, b))
        fn(p, out)
        assert bytes(out) == expected+bytes([0xcc]*(256-len(expected))), name
        assert bytes(p) == data, name
