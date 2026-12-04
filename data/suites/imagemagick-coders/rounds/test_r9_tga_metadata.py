import struct

import pytest

from test_r1_roundtrip import ok, pixels


@pytest.mark.parametrize('depth', [5, 8])
@pytest.mark.parametrize('alpha', [False, True])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_tga_indexed_palette_depth_and_transparency(run_cli, tmp_path, depth, alpha, compression):
    raw = b'\xff\0\0\xff\0\0\xff' + (b'\0' if alpha else b'\xff')
    source = tmp_path / 'pixels.rgba'
    source.write_bytes(raw)
    path = tmp_path / 'palette.tga'
    ok(run_cli, '-size', '2x1', '-depth', '8', 'RGBA:' + str(source),
       '-alpha', 'on' if alpha else 'off', '-type', 'PaletteAlpha' if alpha else 'Palette',
       '-depth', str(depth), '-compress', compression, path)
    data = path.read_bytes()
    map_bits = 16 if depth == 5 else 32 if alpha else 24
    assert data[:8] == struct.pack('<BBBHHB', 0, 1, 9 if compression == 'RLE' else 1, 0, 2, map_bits)
    stride = map_bits // 8
    palette = {data[18 + i * stride:18 + (i + 1) * stride] for i in range(2)}
    # Palette quantization canonicalizes fully transparent pixels to black.
    if depth == 5:
        expected = {b'\0\xfc' if alpha else b'\0\x7c', b'\0\0' if alpha else b'\x1f\0'}
    else:
        expected = {b'\0\0\xff' + (b'\xff' if alpha else b''),
                    b'\0\0\0\0' if alpha else b'\xff\0\0'}
    assert palette == expected
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0' + (bytes(3) if alpha else b'\0\0\xff')


@pytest.mark.parametrize('opacity', [0, 128, 255])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_tga_sixteen_bit_truecolor_alpha_threshold(run_cli, tmp_path, opacity, compression):
    source = tmp_path / 'pixel.rgba'
    source.write_bytes(bytes([255, 0, 0, opacity]) * 4)
    path = tmp_path / 'truecolor.tga'
    ok(run_cli, '-size', '2x2', '-depth', '8', 'RGBA:' + str(source),
       '-type', 'TrueColorAlpha', '-depth', '5', '-compress', compression, path)
    data = path.read_bytes()
    assert (data[2], data[16], data[17]) == (10 if compression == 'RLE' else 2, 16, 33)
    out = tmp_path / 'decoded.rgba'
    ok(run_cli, path, '-depth', '8', 'RGBA:' + str(out))
    assert out.read_bytes() == bytes([255, 0, 0, 255 if opacity > 127 else 0]) * 4


@pytest.mark.parametrize('comment_length', [0, 1, 254, 255, 256, 400])
@pytest.mark.parametrize('page', ['+12+34', '+65535+65535', '+65536+65536', '-12-34'])
def test_tga_comment_limit_and_origin_fields(run_cli, tmp_path, comment_length, page):
    comment = 'c' * comment_length
    path = tmp_path / 'comment.tga'
    ok(run_cli, '-size', '2x2', 'xc:red', '-type', 'TrueColor',
       '-set', 'comment', comment, '-page', page, path)
    data = path.read_bytes()
    retained = min(comment_length, 255)
    assert data[0] == retained
    assert data[18:18 + retained] == b'c' * retained
    origin = (12, 34) if page == '+12+34' else (65535, 65535) if page == '+65535+65535' else (0, 0)
    assert struct.unpack_from('<HH', data, 8) == origin
    # ReadTGAImage zeroes tga_info after reading id_length, so the comment
    # is ignored even though the writer puts it in the expected header slot.
    assert ok(run_cli, 'identify', '+ping', '-format', '%c|%X,%Y', path).stdout == f'|+{origin[0]},+{origin[1]}'


@pytest.mark.parametrize('length', [1, 17])
def test_tga_incomplete_header_after_valid_type(run_cli, tmp_path, length):
    header = struct.pack('<BBBHHBHHHHBB', 0, 0, 2, 0, 0, 0, 0, 0, 1, 1, 24, 32)
    path = tmp_path / 'header.tga'
    path.write_bytes(header[:length])
    result = run_cli('identify', '+ping', '-debug', 'Coder', 'TGA:' + str(path))
    assert result.exit_code == 1
    assert ('ImproperImageHeader' if length == 1 else 'UnableToReadImageData') in result.stderr


@pytest.mark.parametrize('retained', [0, 1, 7])
def test_tga_truncated_identifier_has_no_comment(run_cli, tmp_path, retained):
    path = tmp_path / 'short-comment.tga'
    path.write_bytes(struct.pack('<BBBHHBHHHHBB', 8, 0, 2, 0, 0, 0,
                                 0, 0, 1, 1, 24, 32) + b'c' * retained)
    assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h|%c', 'TGA:' + str(path)).stdout == '1,1|'
    result = run_cli('identify', '+ping', '-debug', 'Coder', 'TGA:' + str(path))
    if retained < 3:
        assert result.exit_code == 1
        assert 'UnableToReadImageData' in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert pixels(run_cli, 'TGA:' + str(path), tmp_path) == b'ccc'
