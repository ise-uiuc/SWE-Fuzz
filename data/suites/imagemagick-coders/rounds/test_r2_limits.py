import struct

import pytest

from test_r1_documents import dcm, xcf, wpg2
from test_r1_edges import pcx_image, pict_stream
from test_r1_metadata import masked_psd
from test_r1_profiles import mat_matrix
from test_r1_rasters import bmp, dds, viff
from test_r1_validation import sgi_header
from test_r2_matrices_miff import miff_header


def sample(fmt):
    return {
        'PSD': masked_psd(), 'XCF': xcf(), 'DDS': dds(bytes(8)),
        'BMP': bmp(), 'TGA': struct.pack('<BBBHHBHHHHBB', 0, 0, 2, 0, 0, 0, 0, 0, 2, 2, 24, 32) + bytes(12),
        'PICT': pict_stream(0, b''), 'WPG': wpg2(), 'SGI': sgi_header(),
        'PCX': pcx_image(), 'MIFF': miff_header() + bytes(12),
        'MAT': mat_matrix(), 'DCM': dcm(), 'VIFF': viff(),
    }[fmt]


@pytest.mark.parametrize('fmt', ['PSD', 'XCF', 'DDS', 'BMP', 'TGA', 'PICT', 'WPG', 'SGI', 'PCX', 'MIFF', 'MAT', 'DCM', 'VIFF'])
@pytest.mark.parametrize('resource', ['width', 'height', 'cache'])
def test_decoder_resource_limits(run_cli, tmp_path, fmt, resource):
    path = tmp_path / ('limited.' + fmt.lower())
    path.write_bytes(sample(fmt))
    args = ['-limit', resource, '1'] if resource != 'cache' else ['-limit', 'memory', '0', '-limit', 'map', '0', '-limit', 'disk', '0']
    result = run_cli('identify', '+ping', *args, fmt + ':' + str(path), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    assert ('CacheResourcesExhausted' if resource == 'cache' else 'WidthOrHeightExceedsLimit') in result.stderr


@pytest.mark.parametrize('fmt', ['BMP', 'BMP2', 'BMP3', 'TGA', 'WPG', 'SGI', 'PCX', 'DCX', 'MIFF', 'MAT', 'PSD', 'PSB', 'DDS', 'PICT', 'VIFF'])
def test_writer_cannot_open_directory(run_cli, tmp_path, fmt):
    result = run_cli('-size', '2x2', 'xc:red', fmt + ':' + str(tmp_path), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    assert 'UnableToOpenBlob' in result.stderr
