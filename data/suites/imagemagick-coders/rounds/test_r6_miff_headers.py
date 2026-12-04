"""Read hand-authored MIFF headers through the public command line."""
import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header, check_rejected


@pytest.mark.parametrize('letter', 'abcdegimopqrstuvwz')
@pytest.mark.parametrize('uppercase', [False, True])
def test_miff_property_fallback_for_each_keyword_family(run_cli, tmp_path, letter, uppercase):
    key = letter + 'custom'
    if uppercase:
        key = key.upper()
    path = tmp_path / 'property.miff'
    path.write_bytes(miff_header(key + '={exact value}') + bytes(12))
    assert ok(run_cli, path, '-format', '%[' + key + ']', 'info:').stdout == 'exact value'


@pytest.mark.parametrize('kind', ['comment', 'property', 'directory'])
@pytest.mark.parametrize('length', [4096, 17000])
def test_miff_growing_header_strings(run_cli, tmp_path, kind, length):
    value = 'a' * length
    path = tmp_path / 'long.miff'
    if kind == 'directory':
        path.write_bytes(miff_header('montage=1x1+0+0') + value.encode() + b'\0' + bytes(12))
        rewritten = tmp_path / 'rewritten.miff'
        ok(run_cli, path, rewritten)
        assert value.encode() + b'\0' in rewritten.read_bytes()
    else:
        extra = '{' + value + '}' if kind == 'comment' else 'custom={' + value + '}'
        path.write_bytes(miff_header(extra) + bytes(12))
        key = 'comment' if kind == 'comment' else 'custom'
        assert ok(run_cli, path, '-format', '%[' + key + ']', 'info:').stdout == value


@pytest.mark.parametrize('profiles', ['', 'profile=custom '])
def test_miff_duplicate_identifier_cleans_profile_list(run_cli, tmp_path, profiles):
    path = tmp_path / 'duplicate.miff'
    path.write_bytes(miff_header(profiles + 'id=ImageMagick') + bytes(12))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('depth', [8, 16, 32])
def test_miff_colormap_size_guard_after_color_count_guard(run_cli, tmp_path, depth):
    path = tmp_path / 'palette.miff'
    # The header alone exceeds 100 bytes, but not the 300/600/1200 bytes
    # needed for 100 RGB entries. No palette or raster follows.
    path.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=100, depth=depth))
    check_rejected(run_cli, path, 'InsufficientImageDataInFile', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('uppercase', [False, True])
def test_miff_uppercase_structural_keywords(run_cli, tmp_path, uppercase):
    header = ('id=ImageMagick class=DirectClass colorspace=sRGB columns=2 rows=2 depth=8 '
              'alpha-trait=Undefined background-color=red border-color=blue blue-primary=0.1 '
              'channel-mask=7ffffff compression=None delay=7 dispose=Previous endian=LSB '
              'gamma=1 gravity=Center green-primary=0.2 iterations=2 matte=False mattecolor=white '
              'number-channels=3 number-meta-channels=0 orientation=TopRight page=8x9+2+3 '
              'pixel-intensity=Rec709Luma quality=77 quantum-format=Unsigned red-primary=0.4 '
              'rendering-intent=Perceptual resolution=72 scene=4 ticks-per-second=100 tile-offset=+1+2 '
              'type=TrueColor units=PixelsPerInch version=1.0 white-point=0.5')
    if uppercase:
        header = ' '.join(k.upper() + '=' + v for k, v in (word.split('=', 1) for word in header.split()))
    path = tmp_path / 'keywords.miff'
    path.write_bytes((header + '\n:\x1a').encode() + b'\xff\0\0' * 4)
    assert ok(run_cli, path, '-format', '%w,%h,%[orientation],%X,%Y', 'info:').stdout == '2,2,TopRight,+2,+3'
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('length', [0, 0xffffffff])
def test_miff_invalid_profile_size_keeps_raster_position(run_cli, tmp_path, length):
    path = tmp_path / 'profile.miff'
    path.write_bytes(miff_header('profile=custom') + struct.pack('>I', length) + b'\xff\0\0' * 4)
    # Invalid profile sizes terminate the profile loop immediately; the next
    # bytes still belong to the raster.
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0' * 4
