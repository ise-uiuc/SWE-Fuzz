"""Compare DDS block decoding with BC1/BC3 and reject oversized buffers."""
import random
import struct

import pytest

from test_r1_rasters import viff
from test_r1_roundtrip import pixels
from test_r2_embedded import encapsulated_dcm
from test_r5_dds_fits import decoded_block
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('compression', ['dxt1', 'dxt5'])
@pytest.mark.parametrize('cluster', [False, True])
@pytest.mark.parametrize('weight', [False, True])
def test_dds_many_endpoint_and_alpha_distributions(run_cli, tmp_path, compression, cluster, weight):
    rng = random.Random(120031)
    width, height = 16, 256
    samples = bytearray(width * height * 4)
    for by in range(height // 4):
        for bx in range(width // 4):
            block = by * 4 + bx
            palette = [bytes(rng.randrange(256) for _ in range(4)) for _ in range(1 + block % 16)]
            for y in range(4):
                for x in range(4):
                    rgba = palette[rng.randrange(len(palette))]
                    if block % 5 == 0:
                        rgba = rgba[:3] + bytes([0 if (x + y) % 2 else 255])
                    at = ((by * 4 + y) * width + bx * 4 + x) * 4
                    samples[at:at + 4] = rgba
    source = tmp_path / 'blocks.rgba'
    source.write_bytes(samples)
    target = tmp_path / 'blocks.dds'
    result = run_cli('-limit', 'thread', '1', '-size', f'{width}x{height}', '-depth', '8',
                     'RGBA:' + str(source), '-define', 'dds:compression=' + compression,
                     '-define', 'dds:mipmaps=0', '-define', 'dds:cluster-fit=' + str(cluster).lower(),
                     '-define', 'dds:weight-by-alpha=' + str(weight).lower(), str(target))
    assert result.exit_code == 0, result.stderr
    raw = target.read_bytes()
    stride = 16 if compression == 'dxt5' else 8
    assert len(raw) == 128 + stride * 256
    assert raw[84:88] == (b'DXT5' if compression == 'dxt5' else b'DXT1')
    expected = bytearray(len(samples))
    for by in range(height // 4):
        for bx in range(width // 4):
            at = 128 + (by * 4 + bx) * stride
            block = decoded_block(raw[at:at + stride], compression)
            for y in range(4):
                start = ((by * 4 + y) * width + bx * 4) * 4
                expected[start:start + 16] = block[y * 16:y * 16 + 16]
    output = tmp_path / 'decoded.rgba'
    result = run_cli(str(target), '-depth', '8', 'RGBA:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == expected


@pytest.mark.parametrize('depth,width', [(8, 1864136), (16, 932068)])
@pytest.mark.parametrize('layers', [False, True])
def test_photoshop_packbits_buffer_exceeds_memory_policy(run_cli, tmp_path, depth, width, layers):
    target = tmp_path / 'header.psb'
    result = run_cli('-limit', 'thread', '1', '-limit', 'width', 'unlimited',
                     '-size', f'{width}x1', 'xc:red', '-type', 'TrueColor', '-depth', str(depth),
                     '-compress', 'RLE', '-define', 'psd:write-layers=' + str(layers).lower(),
                     str(target), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr
    raw = target.read_bytes()
    assert raw[:6] == b'8BPS\0\2'
    assert struct.unpack_from('>HIIHH', raw, 12) == (3, 1, width, depth, 3)
    if not layers:
        offset = 34 + struct.unpack_from('>I', raw, 30)[0]
        assert raw[offset:] == bytes(8)


@pytest.mark.parametrize('syntax', ['1.2.840.10008.1.2.4.50', '1.2.840.10008.1.2.4.90'])
def test_dicom_fragment_eof_after_length_validation(run_cli, tmp_path, syntax):
    raw = encapsulated_dcm(b'broken', syntax, table=False)
    offset = raw.index(b'\xfe\xff\0\xe0') + 8
    # The first empty item is the basic offset table. The next item declares
    # fewer bytes than the whole DICOM, but more than the remaining fragment.
    raw = bytearray(raw[:offset + 8] + b'x')
    struct.pack_into('<I', raw, offset + 4, len(raw) - 1)
    source = tmp_path / 'short-fragment.dcm'
    source.write_bytes(raw)
    result = run_cli('identify', '+ping', str(source), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    assert 'UnexpectedEndOfFile' in result.stderr


@pytest.mark.parametrize('storage,packing,values', [
    (2, 'h', [-1, 0, 255, 32767]), (4, 'i', [-100000, 0, 255, 100000]),
    (5, 'f', [-1, 0, 255, 100000]), (9, 'd', [-1, 0, 255, 100000]),
])
@pytest.mark.parametrize('scheme', [1, 3])
def test_viff_numeric_indices_outside_unsigned_byte_range(run_cli, tmp_path, storage, packing, values, scheme):
    raw = bytearray(viff(storage=storage))[:1024]
    for field, value in ((13, scheme), (14, 1), (15, 1), (16, 256)):
        struct.pack_into('>I', raw, 520 + 4 * field, value)
    # VIFF swaps short, integer and float rasters, but retains host order for
    # doubles even when the header declares the big-endian machine type.
    raw += bytes(range(256)) + struct.pack(('<' if storage == 9 else '>') + packing * 4, *values)
    source = tmp_path / 'indices.viff'
    source.write_bytes(raw)
    assert pixels(run_cli, source, tmp_path) == bytes(6) + b'\xff' * 6
