import struct
import zlib

import pytest

from test_r1_rasters import viff
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected, miff_header


@pytest.mark.parametrize('storage', [2, 4, 5, 9])
@pytest.mark.parametrize('bands', [1, 2, 3, 4])
@pytest.mark.parametrize('values', [[0, 0, 0, 0], [-1, 0, 2, 1]])
def test_viff_numeric_scale_extremes(run_cli, tmp_path, storage, bands, values):
    path = tmp_path / 'scaled.viff'
    path.write_bytes(viff(storage=storage, bands=bands, endian='<', values=values * bands))
    # Numeric VIFF stretches to QuantumRange, then CastDoubleToUChar clips
    # samples to 255. All nonminimum values in this ramp therefore become 255.
    row = [0, 0, 0, 0] if values == [0] * 4 else [0, 255, 255, 255]
    assert pixels(run_cli, path, tmp_path) == bytes(c for c in row for _ in range(3))


@pytest.mark.parametrize('storage,pack', [(0, 'B'), (1, 'B'), (2, 'h'), (4, 'i'), (5, 'f'), (7, 'd')])
@pytest.mark.parametrize('rows', [1, 2, 4])
@pytest.mark.parametrize('scheme', [1, 3])
def test_viff_map_rows_and_default_storage(run_cli, tmp_path, storage, pack, rows, scheme):
    data = bytearray(viff(endian='<'))[:1024]
    for field, value in ((13, scheme), (14, storage), (15, rows), (16, 2)):
        struct.pack_into('<I', data, 520 + field * 4, value)
    data += struct.pack('<' + pack * (rows * 2), *([0, 255] * rows)) + bytes([1]) * 4
    path = tmp_path / 'maps.viff'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('bands', [3, 4])
@pytest.mark.parametrize('scheme', [1, 3])
def test_viff_direct_pixels_with_colormap(run_cli, tmp_path, bands, scheme):
    data = bytearray(viff(bands=bands, endian='<'))[:1024]
    for field, value in ((13, scheme), (14, 1), (15, 3), (16, 65536)):
        struct.pack_into('<I', data, 520 + field * 4, value)
    data += bytes([255]) * 65536 + bytes(131072) + bytes(4 * bands)
    path = tmp_path / 'direct-map.viff'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('length', [520, 600, 1023, 1024, 1025, 1030])
def test_viff_truncated_map_and_raster(run_cli, tmp_path, length):
    path = tmp_path / 'short.viff'
    path.write_bytes(viff(endian='<', map_storage=2, scheme=1)[:length])
    check_rejected(run_cli, path, 'UnexpectedEndOfFile' if length < 1024 else 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('suffix', [b' ', b'garbage', b'I', b'id=ImageMagick columns=0 rows=1 depth=8\n:\x1a'])
def test_miff_trailing_stream(run_cli, tmp_path, suffix):
    path = tmp_path / 'tail.miff'
    path.write_bytes(miff_header() + bytes(12) + suffix)
    if suffix.startswith(b'I') or suffix.startswith(b'id='):
        check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)
    else:
        assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize('keyword', ['number-meta-channels=64', 'number-channels=64', 'depth=0', 'depth=65'])
def test_miff_header_channel_and_depth_bounds(run_cli, tmp_path, keyword):
    path = tmp_path / 'bounds.miff'
    path.write_bytes(miff_header(keyword) + bytes(12))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
def test_miff_multispectral_packets(run_cli, tmp_path, compression):
    raw = bytes([255, 0, 0, 77]) * 4
    if compression == 'Zip':
        encoded = zlib.compress(raw)
        raw = struct.pack('>I', len(encoded)) + encoded
    path = tmp_path / 'meta.miff'
    path.write_bytes(miff_header('number-channels=3 number-meta-channels=1', compression=compression, version='1.0') + raw)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('endian', ['MSB', 'LSB'])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_miff_default_grayscale_palette(run_cli, tmp_path, endian, compression):
    raw = b'\xff\x03' if compression == 'RLE' else b'\xff' * 4
    path = tmp_path / 'ramp.miff'
    path.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=0, compression=compression, endian=endian) + raw)
    # The RLE path sets only the index; the default palette's pixel channels
    # stay at their initialized zero values until a SyncImage is requested.
    assert pixels(run_cli, path, tmp_path) == bytes([0 if compression == 'RLE' else 255]) * 12

