"""Select/load/store idioms, side effects, masks, and target profitability."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed
from test_r2_memory_chains import aligned_bytes


def module():
    definitions, cases = [], []
    for bits, n in ((8,16), (16,8), (32,4), (64,2), (32,8), (64,4), (32,16)):
        vt, bt = f'<{n} x i{bits}>', f'<{n} x i1>'
        for invert in (False, True):
            for mode in ('ordinary', 'other_load', 'volatile_load', 'volatile_store', 'side_effect', 'load_mask', 'extra_use'):
                for align in (1, 16):
                    name = f'r7_condstore_{len(cases)}'
                    oldptr = '%q' if mode == 'other_load' else '%p'
                    loadvol = 'volatile ' if mode == 'volatile_load' else ''
                    storevol = 'volatile ' if mode == 'volatile_store' else ''
                    body = f'%old = load {loadvol}{vt}, ptr {oldptr}, align {align}\n%new = load {vt}, ptr %q, align {align}\n'
                    if mode == 'load_mask':
                        body += f'%cmp = icmp slt {vt} %old, %new\n'
                    else:
                        body += f'%mask = load {vt}, ptr %maskptr, align {align}\n%cmp = icmp slt {vt} %mask, zeroinitializer\n'
                    a, b = ('%old', '%new') if invert else ('%new', '%old')
                    body += f'%selected = select {bt} %cmp, {vt} {a}, {vt} {b}\n'
                    if mode == 'side_effect':
                        body += 'store volatile i8 91, ptr %side, align 1\n'
                    body += f'store {storevol}{vt} %selected, ptr %p, align {align}\n'
                    if mode == 'extra_use':
                        body += f'%more = getelementptr i8, ptr %p, i64 128\nstore {vt} %old, ptr %more, align {align}\n'
                    definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %maskptr, ptr %side) {{\n{body}ret void\n}}')
                    cases.append((name, bits, n, invert, mode))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell'), ('-O2', '-disable-cgp', '-mcpu=znver3')])
def test_vector_selects_preserve_unselected_memory(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, invert, mode in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*4
        fn.restype = None
        for seed in (0, 177):
            p = bytearray((j*17+seed+7)&255 for j in range(256))
            q = bytes((j*29+seed+131)&255 for j in range(256))
            masks = bytes((j*41+seed+37)&255 for j in range(256))
            side = bytes([0xa5]*256)
            backing = [aligned_bytes(x) for x in (p, q, masks, side)]
            old = q if mode == 'other_load' else bytes(p)
            for j in range(n):
                start, end = j*bits//8, (j+1)*bits//8
                if mode == 'load_mask':
                    cond = signed(int.from_bytes(old[start:end], 'little'), bits) < signed(int.from_bytes(q[start:end], 'little'), bits)
                else:
                    cond = signed(int.from_bytes(masks[start:end], 'little'), bits) < 0
                p[start:end] = q[start:end] if cond != invert else old[start:end]
            if mode == 'extra_use':
                p[128:128+n*bits//8] = old[:n*bits//8]
            if mode == 'side_effect':
                side = bytes([91])+side[1:]
            fn(*(v for _, v in backing))
            assert [bytes(v) for _, v in backing] == [p, q, masks, side], (name, seed)


@pytest.mark.parametrize('attrs', ['+avx512vl', '-avx512vl'])
def test_conditional_store_with_avx512_mask_legality(run_cli, tmp_path, attrs):
    ir, cases = module()
    src = tmp_path/'masked.ll'
    src.write_text(ir)
    result = run_cli('-mtriple=x86_64', '-mcpu=skylake-avx512', f'-mattr={attrs}',
                     '-O2', '-disable-cgp', str(src), '-o', '-', timeout=90)
    assert result.exit_code == 0, result.stderr
    name = next(name for name,bits,n,invert,mode in cases
                if bits == 32 and n == 16 and not invert and mode == 'ordinary')
    body = result.stdout.split(name+':',1)[1].split('.Lfunc_end',1)[0]
    # For a full 512-bit vector both feature settings have legal v16i1 masks.
    # The load/select/store becomes a store guarded by a k-register mask.
    assert '\tvmovdqu32\t' in body, body
    assert '{%k' in body, body
    assert '\tretq' in body, body
