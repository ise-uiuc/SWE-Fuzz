"""Carry consumers and narrowing overflow-free average identities."""
import ctypes

import pytest
from test_r1_scalar import compile_library, signed


def carry_average_module():
    declarations, definitions, cases = set(), [], []
    def add(body, loaded, written, oracle):
        name = f'carryavg{len(cases)}'
        definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}')
        cases.append((name, loaded, written, oracle))
    for bits in (32, 64, 128, 256):
        t = f'i{bits}'
        for op in ('uadd', 'usub'):
            intrinsic = f'llvm.{op}.with.overflow.i{bits}'
            declarations.add(f'declare {{ {t}, i1 }} @{intrinsic}({t}, {t})')
            for dst in (8, 16, 32, 64):
                if dst > bits:
                    continue
                for mode in ('carry_sub', 'carry_add', 'sum_sub_carry', 'neg_carry', 'chain_add', 'chain_sub', 'sext_carry'):
                    body = f'%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n%pair = call {{ {t}, i1 }} @{intrinsic}({t} %a, {t} %b)\n%sum = extractvalue {{ {t}, i1 }} %pair, 0\n%flag = extractvalue {{ {t}, i1 }} %pair, 1\n%carry = zext i1 %flag to {t}\n'
                    expressions = {'carry_sub': f'sub {t} %carry, %a', 'carry_add': f'add {t} %carry, %a',
                                   'sum_sub_carry': f'sub {t} %sum, %carry', 'neg_carry': f'sub {t} 0, %carry',
                                   'chain_add': f'add {t} %sum, %carry', 'chain_sub': f'sub {t} %sum, %a',
                                   'sext_carry': f'add {t} %sum, %scarry'}
                    if mode == 'sext_carry':
                        body += f'%scarry = sext i1 %flag to {t}\n'
                    body += f'%value = {expressions[mode]}\n'
                    if dst != bits:
                        body += f'%result = trunc {t} %value to i{dst}\n'
                        value = '%result'
                    else:
                        value = '%value'
                    body += f'store i{dst} {value}, ptr %out, align 1'
                    def oracle(p, q, bits=bits, dst=dst, op=op, mode=mode):
                        a = int.from_bytes(p[:bits // 8], 'little')
                        b = int.from_bytes(q[:bits // 8], 'little')
                        c = int(a + b >= 1 << bits) if op == 'uadd' else int(a < b)
                        s = a + b if op == 'uadd' else a - b
                        v = {'carry_sub': c - a, 'carry_add': c + a, 'sum_sub_carry': s - c,
                             'neg_carry': -c, 'chain_add': s + c, 'chain_sub': s - a, 'sext_carry': s - c}[mode]
                        return (v & ((1 << dst) - 1)).to_bytes(dst // 8, 'little')
                    add(body, bits // 8, dst // 8, oracle)
    for bits in (8, 16, 32):
        for n in (2, 4, 8, 16):
            t, wide = f'<{n} x i{bits}>', f'<{n} x i{bits * 2}>'
            for ext in ('zext', 'sext'):
                for shift in ('lshr', 'ashr'):
                    for ceil in (False, True):
                        body = f'%a = load {t}, ptr %p, align 1\n%b = load {t}, ptr %q, align 1\n%wa = {ext} {t} %a to {wide}\n%wb = {ext} {t} %b to {wide}\n%xor = xor {wide} %wa, %wb\n%half = {shift} {wide} %xor, <' + ', '.join([f'i{bits * 2} 1'] * n) + '>\n'
                        body += f'%logic = {"or" if ceil else "and"} {wide} %wa, %wb\n%average = {"sub" if ceil else "add"} {wide} %logic, %half\n%r = trunc {wide} %average to {t}\nstore {t} %r, ptr %out, align 1'
                        def oracle(p, q, bits=bits, n=n, ext=ext, shift=shift, ceil=ceil):
                            out = []
                            mask = (1 << (bits * 2)) - 1
                            for j in range(n):
                                a = int.from_bytes(p[j * bits // 8:(j + 1) * bits // 8], 'little')
                                b = int.from_bytes(q[j * bits // 8:(j + 1) * bits // 8], 'little')
                                if ext == 'sext':
                                    a, b = signed(a, bits) & mask, signed(b, bits) & mask
                                x = a ^ b
                                half = (signed(x, bits * 2) if shift == 'ashr' else x) >> 1
                                val = (a | b) - half if ceil else (a & b) + half
                                out.append((val & ((1 << bits) - 1)).to_bytes(bits // 8, 'little'))
                            return b''.join(out)
                        add(body, n * bits // 8, n * bits // 8, oracle)
    return '\n'.join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-mcpu=haswell', '-combiner-topological-sorting=true')])
def test_carry_consumers_and_widened_average_identities(run_cli, tmp_path, options):
    ir, cases = carry_average_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, loaded, written, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 3
        fn.restype = None
        pairs = [(bytes([x] * 128), bytes([y] * 128)) for x, y in ((0, 0), (255, 1), (0, 255), (255, 255), (128, 127))]
        pairs += [(bytes((j * 19 + 7) & 255 for j in range(128)), bytes((j * 31 + 11) & 255 for j in range(128)))]
        for p, q in pairs:
            pp, qq, out = (ctypes.c_ubyte * 128)(*p), (ctypes.c_ubyte * 128)(*q), (ctypes.c_ubyte * 128)(*([0xcc] * 128))
            fn(pp, qq, out)
            assert bytes(out) == oracle(p, q) + bytes([0xcc] * (128 - written)), name
            assert bytes(pp) == p, name
            assert bytes(qq) == q, name
