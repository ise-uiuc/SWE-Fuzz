import struct

import pytest

from test_r1_rasters import bmp, viff
from test_r1_roundtrip import ok, pixels
from test_r1_validation import sgi_header
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('bits', [1, 4, 8, 16, 24, 32, 64])
@pytest.mark.parametrize('topdown', [False, True])
def test_bmp_second_image_each_pixel_layout(run_cli, tmp_path, bits, topdown):
    first = bytearray(bmp(bits=24, raster=bytes(24)))
    second = bytearray(bmp(bits=bits, raster=bytes(8 * max(bits // 8, 1)), topdown=topdown))
    # Different raster offsets avoid the reader's repeated-offset guard.
    offset = struct.unpack_from('<I', second, 10)[0]
    second[offset:offset] = b'\0'
    struct.pack_into('<I', second, 10, offset + 1)
    struct.pack_into('<I', second, 2, len(second))
    path = tmp_path / 'sequence.bmp'
    path.write_bytes(first + second)
    assert pixels(run_cli, path, tmp_path, '-define', 'bmp:ignore-filesize=true') == bytes(48)
    assert ok(run_cli, 'identify', '+ping', '-define', 'bmp:ignore-filesize=true',
              '-format', '%w,%h,%s;', path).stdout == '4,2,0;4,2,1;'


@pytest.mark.parametrize('bytes_per_sample', [1, 2])
@pytest.mark.parametrize('bands', [1, 2, 3, 4])
def test_sgi_second_image_each_channel_layout(run_cli, tmp_path, bytes_per_sample, bands):
    first = sgi_header()[:512] + bytes(12)
    second = sgi_header()[:512]
    second[3] = bytes_per_sample
    struct.pack_into('>H', second, 10, bands)
    second += bytes(4 * bands * bytes_per_sample)
    path = tmp_path / 'sequence.sgi'
    path.write_bytes(first + second)
    assert pixels(run_cli, path, tmp_path) == bytes(24)
    assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h,%s;', path).stdout == '2,2,0;2,2,1;'


@pytest.mark.parametrize('bands', [1, 2, 3, 4])
@pytest.mark.parametrize('storage', [1, 2, 4, 5, 9])
def test_viff_second_numeric_image(run_cli, tmp_path, bands, storage):
    path = tmp_path / 'sequence.viff'
    path.write_bytes(viff() + viff(storage=storage, bands=bands, values=[0] * (4 * bands)))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12 + bytes(12)
    assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h,%s;', path).stdout == '2,2,0;2,2,1;'


@pytest.mark.parametrize('bits', [1, 8, 15, 16, 24, 32])
@pytest.mark.parametrize('rle', [False, True])
@pytest.mark.parametrize('remaining', [0, 1])
def test_tga_partial_pixel_packets(run_cli, tmp_path, bits, rle, remaining):
    kind = (3 if bits in (1, 8) else 2) + (8 if rle else 0)
    header = struct.pack('<BBBHHBHHHHBB', 0, 0, kind, 0, 0, 0, 0, 0, 2, 2, bits, 32)
    path = tmp_path / 'short.tga'
    path.write_bytes(header + (b'\x03' if rle else b'') + bytes(remaining))
    check_rejected(run_cli, path, 'UnableToReadImageData', tmp_path)


@pytest.mark.parametrize('bits', range(2, 15))
def test_tga_nonstandard_depth_uses_byte_grayscale(run_cli, tmp_path, bits):
    path = tmp_path / 'gray.tga'
    path.write_bytes(struct.pack('<BBBHHBHHHHBB', 0, 0, 3, 0, 0, 0,
                                 0, 0, 2, 2, bits, 32) + bytes([0, 85, 170, 255]))
    assert pixels(run_cli, path, tmp_path) == bytes(v for v in (0, 85, 170, 255) for _ in range(3))


@pytest.mark.parametrize('fmt', ['PICT', 'PCT'])
@pytest.mark.parametrize('alpha', ['off', 'set'])
def test_pict_jpeg_writer_reports_missing_encoder(run_cli, tmp_path, fmt, alpha):
    result = run_cli('-debug', 'Coder', '-size', '4x4', 'xc:red', '-alpha', alpha,
                     '-type', 'Palette', '-compress', 'JPEG', fmt + ':' + str(tmp_path / 'jpeg.pict'))
    assert result.exit_code == 1
    assert 'NoEncodeDelegateForThisImageFormat' in result.stderr
    assert 'JPEG' in result.stderr
