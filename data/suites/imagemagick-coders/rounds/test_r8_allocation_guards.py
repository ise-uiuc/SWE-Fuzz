import struct

import pytest

from test_r1_edges import pcx_image, dicom_tag
from test_r1_rasters import viff
from test_r1_documents import dcm
from test_r1_roundtrip import ok
from test_r2_embedded import encapsulated_dcm
from test_r2_pcx import dcx_frame
from test_r2_matrices_miff import check_rejected
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('planes', [1, 3, 6])
def test_pcx_virtual_raster_refused_after_scanline_allocation(run_cli, tmp_path, wrapped, planes):
    frame = bytearray(pcx_image(bits=8, planes=planes, width=1, height=512))[:128]
    struct.pack_into('<H', frame, 66, 65535)
    path = tmp_path / 'large-stride'
    path.write_bytes(dcx_frame(frame) if wrapped else frame)
    packets = 512 * 65535 * planes
    with path.open('r+b') as stream:
        stream.truncate(packets // 32 + 4200)
    # Small image dimensions keep the image cache and scanline below the
    # policy. An invalid temporary directory prevents the large virtual
    # raster from falling back to a file mapping.
    env = policy_env(tmp_path)
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    env['MAGICK_TMPDIR'] = str(blocked)
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     ('DCX:' if wrapped else 'PCX:') + str(path), env=env)
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('syntax', ['1.2.840.10008.1.2.5', '1.2.840.10008.1.2.4.50'])
def test_dicom_expanded_offset_table_exceeds_memory_policy(run_cli, tmp_path, syntax):
    data = encapsulated_dcm(b'xx', syntax, table=False)
    start = data.index(b'\xfe\xff\0\xe0')
    count = 2097153
    path = tmp_path / 'offset-table.dcm'
    path.write_bytes(data[:start] + struct.pack('<HHI', 0xfffe, 0xe000, 4 * count))
    with path.open('r+b') as stream:
        stream.truncate(4 * count + 1024)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('axis', [0, 1])
def test_viff_zero_area_reaches_geometry_guard(run_cli, tmp_path, axis):
    data = bytearray(viff())
    struct.pack_into('>I', data, 520 + axis * 4, 0)
    path = tmp_path / 'zero-area.viff'
    path.write_bytes(data)
    # HeapOverflowSanityCheck treats a zero factor as an allocation error,
    # before the reader's later explicit zero-area check.
    check_rejected(run_cli, path, 'MemoryAllocationFailed', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('big', [False, True])
def test_dicom_meta_unsigned_short_scalar(run_cli, tmp_path, big):
    raw = dcm(big=big)
    # Unknown dictionary entries use the explicit VR; meta scalar values
    # retain little endian even in an explicit big-endian transfer syntax.
    tag = dicom_tag(2, 0x7777, 'US', struct.pack('<H', 1234))
    path = tmp_path / 'meta-scalar.dcm'
    path.write_bytes(raw[:132] + tag + raw[132:])
    result = ok(run_cli, '-verbose', str(path), '-format', '%w,%h', 'info:')
    assert '(0x0002,0x7777): 1234\n' in result.stdout
    assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('size', ['512x4097', '1024x4097'])
def test_sgi_writer_virtual_buffer_refused_by_memory_policy(run_cli, tmp_path, size):
    env = policy_env(tmp_path)
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    path = tmp_path / 'large.sgi'
    # The first size fits the uncompressed buffer, but exceeds the policy
    # in the RLE packet buffer. The second exceeds it in the first buffer.
    result = run_cli('-debug', 'Coder', '-size', size, 'xc:red',
                     '-depth', '8',
                     '-define', 'registry:temporary-path=' + str(blocked), '-compress', 'RLE',
                     str(path), env=env)
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('fmt', ['BMP', 'BMP2', 'BMP3'])
def test_bmp_writer_virtual_raster_refused_after_input_cache(run_cli, tmp_path, fmt):
    env = policy_env(tmp_path)
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    result = run_cli('-debug', 'Coder', '-size', '512x4097', 'xc:red',
                     '-depth', '8', '-type', 'TrueColor',
                     '-define', 'registry:temporary-path=' + str(blocked),
                     fmt + ':' + str(tmp_path / 'large.bmp'), env=env)
    # The writer reserves rows * padded_row_bytes * bytes_per_pixel,
    # which is larger than 16 MiB for this 24-bit image.
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr
