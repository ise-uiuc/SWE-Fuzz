import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header


@pytest.mark.parametrize('fmt', ['PCX', 'DCX', 'BMP', 'BMP2', 'BMP3'])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_eight_bit_palette_writers(run_cli, tmp_path, fmt, compression):
    source = tmp_path / 'palette.miff'
    colors = bytes(v for i in range(64) for v in (i * 4, 0, 0))
    indices = bytes(range(64)) * 2
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=64, columns=64) + colors + indices)
    path = tmp_path / ('palette.' + fmt.lower())
    ok(run_cli, source, '-compress', compression, fmt + ':' + str(path))
    data = path.read_bytes()
    if fmt in ('PCX', 'DCX'):
        frame = data[4100:] if fmt == 'DCX' else data
        assert (frame[3], frame[65]) == (8, 1)
        assert frame[2] == (0 if compression == 'None' else 1)
        assert frame[-769] == 12
        assert frame[-768:-576] == colors
    else:
        assert struct.unpack_from('<H', data, 24 if fmt == 'BMP2' else 28)[0] == 8
    assert pixels(run_cli, path, tmp_path) == colors * 2


@pytest.mark.parametrize('fmt', ['PCX', 'DCX'])
@pytest.mark.parametrize('size', ['65536x1', '1x65536'])
def test_pcx_writer_dimension_bounds(run_cli, tmp_path, fmt, size):
    path = tmp_path / 'large'
    result = run_cli('-size', size, 'xc:red', fmt + ':' + str(path))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


def test_dcx_writer_page_count_limit(run_cli, tmp_path):
    path = tmp_path / 'pages.dcx'
    result = run_cli('-size', '1x1', 'xc:red', '-duplicate', '1024', str(path))
    assert result.exit_code == 1
    assert 'ListLengthExceedsLimit' in result.stderr


@pytest.mark.parametrize('fmt', ['PCX', 'DCX'])
def test_pcx_page_extent_overflow_defaults_to_zero(run_cli, tmp_path, fmt):
    path = tmp_path / 'page'
    ok(run_cli, '-size', '2x2', 'xc:white', '-page', '+65535+65535', '-colorspace', 'CMYK', fmt + ':' + str(path))
    data = path.read_bytes()[4100:] if fmt == 'DCX' else path.read_bytes()
    assert struct.unpack_from('<4H', data, 4) == (0, 0, 1, 1)
    assert pixels(run_cli, fmt + ':' + str(path), tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('fmt', ['MIFF', 'BMP', 'PCX'])
def test_palette_exceeding_byte_index_range(run_cli, tmp_path, fmt):
    source = tmp_path / 'palette.miff'
    colors = b'\xff\xff\0\0\0\0' * 257
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=257, depth=16) + colors + b'\0\0' * 4)
    path = tmp_path / 'promoted'
    ok(run_cli, source, '-depth', '8', fmt + ':' + str(path))
    if fmt == 'MIFF':
        assert b'class=DirectClass' in path.read_bytes()
    elif fmt == 'BMP':
        assert struct.unpack_from('<H', path.read_bytes(), 28)[0] == 24
    else:
        assert path.read_bytes()[65] == 3
    assert pixels(run_cli, fmt + ':' + str(path), tmp_path) == bytes([255, 0, 0]) * 4

