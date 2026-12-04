"""Store packing and load bitcasts preserve exact memory representations."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library
from test_r2_memory_chains import aligned_bytes


def stores_module():
    definitions, cases = [], []

    def add(body, expected):
        name = f"packed_store_{len(cases)}"
        definitions.append(
            f"define void @{name}(ptr noalias %p, ptr noalias %out) {{\n"
            f"{body}\nret void\n}}")
        cases.append((name, expected))

    for ty, size, values in (
        ('i8', 1, [1, 128, 255, 33]),
        ('i16', 2, [1, 32768, 65535, 12345]),
        ('i32', 4, [1, 2147483648, 4294967295, 305419896]),
        ('i64', 8, [1, 9223372036854775808, 18446744073709551615, 305419896]),
        ('float', 4, [1.0, -2.0, 0.0, 0.5]),
        ('double', 8, [1.0, -2.0, 0.0, 0.5]),
    ):
        for count in (2, 3, 4, 8):
            for align in (1, size):
                for reverse in (False, True):
                    lines, data = [], bytearray()
                    for j in range(count):
                        v = values[j % len(values)]
                        literal = f'{v:.1f}' if ty in ('float', 'double') else str(v)
                        lines.extend([
                            f'%d{j} = getelementptr i8, ptr %out, i64 {j * size}',
                            f'store {ty} {literal}, ptr %d{j}, align {align}',
                        ])
                        data.extend(struct.pack('<f' if ty == 'float' else '<d', v)
                                    if ty in ('float', 'double') else v.to_bytes(size, 'little'))
                    if reverse:
                        lines = sum([lines[j:j + 2] for j in range(len(lines) - 2, -1, -2)], [])
                    add('\n'.join(lines), lambda p, data=bytes(data): data)

    # Reassemble extracted scalar and vector lanes, including bitcasts between
    # integer and floating memory types and one-element vector stores.
    for chunks in (1, 2, 4):
        for floating in (False, True):
            for single_vector in (False, True):
                for reverse in (False, True):
                    lines = ['%v = load <16 x i32>, ptr %p, align 16']
                    for j in range(16 // chunks):
                        lane = (16 // chunks - 1 - j if reverse else j) * chunks
                        if chunks == 1:
                            lines.append(f'%x{j} = extractelement <16 x i32> %v, i32 {lane}')
                            ty = 'i32'
                        else:
                            mask = '<' + ', '.join(f'i32 {lane + k}' for k in range(chunks)) + '>'
                            lines.append(f'%x{j} = shufflevector <16 x i32> %v, <16 x i32> poison, <{chunks} x i32> {mask}')
                            ty = f'<{chunks} x i32>'
                        dest_ty = ('<1 x float>' if floating else '<1 x i32>') if chunks == 1 and single_vector else ('float' if floating else 'i32') if chunks == 1 else f'<{chunks} x {"float" if floating else "i32"}>'
                        value = f'%x{j}'
                        if dest_ty != ty:
                            lines.append(f'%cast{j} = bitcast {ty} {value} to {dest_ty}')
                            value = f'%cast{j}'
                        lines.extend([f'%d{j} = getelementptr i8, ptr %out, i64 {j * chunks * 4}',
                                      f'store {dest_ty} {value}, ptr %d{j}, align 4'])
                    def expected(p, chunks=chunks, reverse=reverse):
                        groups = [p[k:k + chunks * 4] for k in range(0, 64, chunks * 4)]
                        return b''.join(groups[::-1] if reverse else groups)
                    add('\n'.join(lines), expected)

    # Range metadata must be dropped when a cast changes the load's scalar
    # width or converts its type to floating point. All samples obey the range.
    for source, dest in (('i32', 'float'), ('i64', 'double'),
                         ('i64', '<2 x i32>'), ('i64', '<4 x i16>')):
        size = 4 if source == 'i32' else 8
        for freeze in (False, True):
            for volatile in (False, True):
                md = '!0' if size == 4 else '!1'
                lines = [f'%v = load {"volatile " if volatile else ""}{source}, ptr %p, align {size}, !range {md}']
                if freeze:
                    lines.append(f'%f = freeze {source} %v')
                lines.extend([f'%c = bitcast {source} {"%f" if freeze else "%v"} to {dest}',
                              f'store {dest} %c, ptr %out, align {size}'])
                add('\n'.join(lines), lambda p, size=size: p[:size])
    return '!0 = !{i32 0, i32 2147483647}\n!1 = !{i64 0, i64 9223372036854775807}\n' + '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'),
                                   ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_constant_and_extracted_stores_and_range_bitcasts(run_cli, tmp_path, options):
    ir, cases = stores_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, expected in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        fn.restype = None
        for seed in (0, 71):
            # Keep the sign bit clear in every word to satisfy range metadata.
            data = bytes((seed + j * 17) & 127 for j in range(128))
            src_buffer, src = aligned_bytes(data)
            out_buffer, out = aligned_bytes(bytes([0xcc] * 128))
            answer = expected(data)
            fn(src, out)
            assert bytes(out) == answer + bytes([0xcc] * (128 - len(answer))), name
            assert bytes(src) == data, name
