import struct

import pytest

from test_r1_metadata import masked_psd
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected, miff_header
from test_r2_psd import flat_psd
from test_r2_wpg import header, record


@pytest.mark.parametrize('layer_type', [b'Lr16', b'Lr32'])
@pytest.mark.parametrize('transparency', [b'', b'Mt16', b'Mt32', b'Mtrn'])
@pytest.mark.parametrize('composite_only', [False, True])
def test_psd_tagged_layer_info(run_cli, tmp_path, layer_type, transparency, composite_only):
    data = masked_psd()
    outer_size = struct.unpack_from('>I', data, 34)[0]
    layer = data[42:38 + outer_size - 4]
    outer = bytes(8)
    if transparency:
        outer += b'8BIM' + transparency + bytes(4)
    outer += b'8BIM' + layer_type + struct.pack('>I', len(layer)) + layer
    path = tmp_path / 'tagged.psd'
    prefix = bytearray(data[:34])
    composite = data[38 + outer_size:]
    if transparency:
        struct.pack_into('>H', prefix, 12, 4)
        composite += b'\xff' * 4
    path.write_bytes(prefix + struct.pack('>I', len(outer)) + outer + composite)
    source = str(path) + ('[0]' if composite_only else '')
    assert ok(run_cli, source, '-format', '%w,%h;', 'info:').stdout == '2,2;' * (1 if composite_only else 2)
    assert pixels(run_cli, source, tmp_path) == b'\xff\0\0' * (4 if composite_only else 8)


@pytest.mark.parametrize('tags', [
    b'', b'XXXX', b'8BIM', b'8BIM????' + bytes(4),
    b'8BIMMt16' + struct.pack('>I', 1),
    b'8BIMMt32' + bytes(4) + b'XXXX',
    b'8BIMMtrn' + bytes(4) + b'8BIM????' + bytes(4),
])
def test_psd_empty_or_unrecognized_tagged_layer_section(run_cli, tmp_path, tags):
    alpha = tags.startswith((b'8BIMMt32' + bytes(4), b'8BIMMtrn' + bytes(4)))
    data = flat_psd(mode=3, channels=4 if alpha else 3, width=2, height=2, raster=b'\xff' * 4 + bytes(8) + (b'\xff' * 4 if alpha else b''))
    outer = bytes(8) + tags
    path = tmp_path / 'empty-layers.psd'
    path.write_bytes(data[:34] + struct.pack('>I', len(outer)) + outer + data[38:])
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0' * 4
    assert ok(run_cli, path, '-format', '%n', 'info:').stdout == '1'


@pytest.mark.parametrize('packet', [b'\x80\xfd\xff', b'\x80\x03\xff\xff\xff\xff', b'\xff\xff\xff\xff'])
@pytest.mark.parametrize('version', [1, 2])
def test_psd_packbits_nop_and_split_runs(run_cli, tmp_path, packet, version):
    data = flat_psd(width=4, height=2, version=version)
    table = struct.pack('>2I' if version == 2 else '>2H', len(packet), len(packet))
    offset = 42 if version == 2 else 38
    path = tmp_path / 'packbits.psd'
    path.write_bytes(data[:offset] + b'\0\1' + table + packet * 2)
    assert pixels(run_cli, path, tmp_path) == b'\xff' * 24


@pytest.mark.parametrize('packet', [b'\x80\x80', b'\x01\xff', b'\x03\xff\xff', b'\xfb\xff', b'\x05' + b'\xff' * 6])
def test_psd_packbits_short_or_overflow_row(run_cli, tmp_path, packet):
    data = flat_psd(width=4, height=2)
    path = tmp_path / 'bad-row.psd'
    path.write_bytes(data[:38] + b'\0\1' + struct.pack('>2H', len(packet), len(packet)) + packet * 2)
    if packet in (b'\xfb\xff', b'\x05' + b'\xff' * 6):
        # DecodePSDPixels stops at the requested row size, accepting the
        # complete prefix of an overlong packet.
        assert pixels(run_cli, path, tmp_path) == b'\xff' * 24
    else:
        check_rejected(run_cli, path, 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('bits', [1, 2, 4, 8])
@pytest.mark.parametrize('width', [1, 3, 4, 7, 8, 9, 11, 16])
@pytest.mark.parametrize('version', [1, 2])
def test_wpg_palette_scanline_boundaries(run_cli, tmp_path, bits, width, version):
    count = 1 << bits
    palette = bytes(c for i in range(count) for c in (255 if i == 1 else 0, 0, 0))
    if version == 2:
        palette = b''.join(palette[i:i + 3] + b'\0' for i in range(0, len(palette), 3))
    colors = record(version, 0x0e if version == 1 else 0x0c, struct.pack('<HH', 0, count) + palette)
    packed = bytearray((width * bits + 7) // 8)
    for x in range(width):
        packed[x * bits // 8] |= 1 << (8 - bits - x * bits % 8)
    bitmap = (struct.pack('<5H', width, 2, bits, 470, 470) + bytes([len(packed) * 2]) + packed * 2 if version == 1 else
              struct.pack('<HHBB', width, 2, {1: 1, 2: 2, 4: 3, 8: 4}[bits], 0) + packed * 2)
    path = tmp_path / 'palette.wpg'
    path.write_bytes(header(version) + colors + record(version, 0x0b if version == 1 else 0x0e, bitmap) + bytes(256))
    assert pixels(run_cli, path, tmp_path) == (b'\xff' * 3 if bits == 1 and version == 1 else b'\xff\0\0') * (width * 2)


@pytest.mark.parametrize('colors', [2, 3, 256])
@pytest.mark.parametrize('width', [7, 8, 9, 16])
def test_viff_writer_grayscale_palette_storage(run_cli, tmp_path, colors, width):
    palette = bytes(v for i in range(colors) for v in [i * 255 // (colors - 1)] * 3)
    indices = bytes(x % colors for x in range(width))
    source = tmp_path / 'gray.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, columns=width, rows=1, colors=colors) + palette + indices)
    target = tmp_path / 'gray.viff'
    ok(run_cli, source, target)
    raw = target.read_bytes()
    assert struct.unpack_from('>I', raw, 564)[0] == (0 if colors == 2 else 1)
    assert len(raw) == 1024 + ((width + 7) // 8 if colors == 2 else width)
    assert ok(run_cli, target, '-format', '%w,%h', 'info:').stdout == f'{width},1'


@pytest.mark.parametrize('alphas', [
    [0, 255, 36, 72, 109, 145, 182, 218] * 2,
    [250, 251, 252, 253] * 4,
    [0, 1, 2, 3] * 4,
    [0, 255] * 8,
])
@pytest.mark.parametrize('cluster', [False, True])
def test_dds_dxt5_alpha_quantization_ranges(run_cli, tmp_path, alphas, cluster):
    source = tmp_path / 'alpha.rgba'
    source.write_bytes(b''.join(bytes([255, 0, 0, a]) for a in alphas))
    target = tmp_path / 'alpha.dds'
    ok(run_cli, '-size', '4x4', '-depth', '8', 'RGBA:' + str(source), '-define', 'dds:mipmaps=0',
       '-define', 'dds:compression=dxt5', '-define', 'dds:cluster-fit=' + str(cluster).lower(), target)
    raw = target.read_bytes()
    assert len(raw) == 144
    assert raw[84:88] == b'DXT5'
    a, b = raw[128:130]
    if alphas[2] == 36:
        assert (a, b) == (255, 0)
    table = [a, b]
    if a > b:
        table += [((7 - j) * a + j * b) // 7 for j in range(1, 7)]
    else:
        table += [((5 - j) * a + j * b) // 5 for j in range(1, 5)] + [0, 255]
    codes = int.from_bytes(raw[130:136], 'little')
    expected = b''.join(bytes([255, 0, 0, table[(codes >> (3 * i)) & 7]]) for i in range(16))
    decoded = tmp_path / 'decoded.rgba'
    ok(run_cli, target, '-depth', '8', 'RGBA:' + str(decoded))
    assert decoded.read_bytes() == expected
