"""Store/load forwarding between scalar and vector memory representations."""
import ctypes

import pytest

from test_r1_scalar import compile_library


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_punned_and_partial_vector_store_forwarding(run_cli, tmp_path, cpu):
    types = [('i8', 1), ('i16', 2), ('i32', 4), ('i64', 8), ('float', 4), ('double', 8),
             ('<2 x i32>', 8), ('<2 x float>', 8), ('<2 x i64>', 16), ('<4 x i32>', 16),
             ('<4 x float>', 16), ('<2 x double>', 16), ('<8 x i16>', 16), ('<16 x i8>', 16),
             ('<4 x i64>', 32), ('<8 x i32>', 32), ('<8 x float>', 32), ('<4 x double>', 32)]
    defs, cases = [], []
    for st, ss in types:
        for lt, ls in types:
            for offset in (0, 1, 4, 16):
                if ss == ls and offset != 0:
                    continue
                name = f'r11_pun_{len(cases)}'
                body = [f'%a = load {st}, ptr %p, align 1', f'store {st} %a, ptr %q, align 1',
                        f'%addr = getelementptr i8, ptr %q, i64 {offset}', f'%b = load {lt}, ptr %addr, align 1',
                        f'store {lt} %b, ptr %out, align 1', '%saved = getelementptr i8, ptr %out, i64 128',
                        f'store {st} %a, ptr %saved, align 1']
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n' + '\n'.join(body) + '\nret void\n}')
                cases.append((name, ss, ls, offset))
    lib = compile_library(run_cli, tmp_path, '\n'.join(defs), '-O2', '-disable-cgp', '-mcpu=' + cpu)
    buf = ctypes.c_ubyte * 256
    # Each float-sized word has a finite, nonzero IEEE encoding, so all
    # reinterpretations can be checked byte for byte without NaN canonicalization.
    source = bytes.fromhex('0100803f020080400300003f04000040') * 16
    initial = bytes.fromhex('050080400600803f070000400800003f') * 16
    for name, ss, ls, offset in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        p, q, out = buf(*source), buf(*initial), buf(*([0xa5] * 256))
        expected_memory = source[:ss] + initial[ss:]
        expected_out = bytearray([0xa5] * 256)
        expected_out[:ls] = expected_memory[offset:offset + ls]
        expected_out[128:128 + ss] = source[:ss]
        fn(p, q, out)
        assert bytes(out) == expected_out, (name, ss, ls, offset)
        assert bytes(q) == expected_memory, (name, ss, ls, offset)
        assert bytes(p) == source
