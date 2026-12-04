"""Use local ImageMagick policies to reject specific oversized requests."""
import struct

import pytest

from test_r1_documents import dcm
from test_r1_profiles import mat_matrix
from test_r1_rasters import viff
from test_r1_roundtrip import pixels
from test_r2_matrices_miff import miff_header
from test_r2_psd import flat_psd
from test_r2_wpg import header, record


def policy_env(tmp_path, name='max-memory-request', value='16MiB'):
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    (config / 'policy.xml').write_text(
        '<policymap><policy domain="system" name="' + name +
        '" value="' + value + '"/></policymap>')
    return {'MAGICK_CONFIGURE_PATH': str(config), 'MAGICK_TMPDIR': str(tmp_path)}


@pytest.mark.parametrize('kind', ['comment', 'property', 'directory'])
def test_miff_header_allocation_refused_by_policy(run_cli, tmp_path, kind):
    value = b'a' * (17 * 1024 * 1024)
    path = tmp_path / 'long.miff'
    if kind == 'directory':
        path.write_bytes(miff_header('montage=1x1') + value + b'\0' + bytes(12))
    else:
        prefix = b'{' if kind == 'comment' else b'custom={'
        path.write_bytes(miff_header()[:-3] + prefix + value + b'}\n:\x1a' + bytes(12))
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert ('UnableToReadImageData' if kind == 'directory' else 'MemoryAllocationFailed') in result.stderr


@pytest.mark.parametrize('version', [1, 2])
def test_psd_image_resource_request_refused_by_policy(run_cli, tmp_path, version):
    data = flat_psd(mode=3, channels=3, width=2, height=2, version=version)
    size = 16 * 1024 * 1024 + 1
    path = tmp_path / 'resources.psd'
    path.write_bytes(data[:30] + struct.pack('>I', size))
    with path.open('r+b') as stream:
        stream.truncate(size + 64)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


def test_xcf_layer_table_request_refused_by_policy(run_cli, tmp_path):
    path = tmp_path / 'layers.xcf'
    # Each XCFLayerInfo includes a 1024-byte name. The offset list stays small;
    # counting it is allowed, while allocating the layer structures is not.
    data = b'gimp xcf file\0' + struct.pack('>5I', 2, 2, 0, 0, 0)
    data += struct.pack('>I', 1) * 20000 + bytes(4)
    path.write_bytes(data)
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', 'list-length', '1000000',
                     str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('element', [0x1200, 0x1201, 0x1202, 0x1203])
def test_dicom_tag_array_request_refused_by_policy(run_cli, tmp_path, element):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    size = 16 * 1024 * 1024 + 2
    path = tmp_path / 'huge-tag.dcm'
    path.write_bytes(data[:offset] + struct.pack('<HH2sHI', 0x28, element, b'OW', 0, size))
    with path.open('r+b') as stream:
        stream.truncate(size + 1024)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('storage,bands', [(1, 4), (2, 3), (5, 3), (9, 3)])
def test_viff_raster_request_refused_by_policy(run_cli, tmp_path, storage, bands):
    data = bytearray(viff(storage=storage, bands=bands))[:1024]
    struct.pack_into('>II', data, 520, 1024, 4097)
    size = 1024 * 4097 * bands * {1: 1, 2: 2, 5: 4, 9: 8}[storage]
    path = tmp_path / 'huge.viff'
    path.write_bytes(data)
    with path.open('r+b') as stream:
        stream.truncate(size + 1024)
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', 'memory', '1MiB',
                     str(path), env=policy_env(tmp_path), timeout=30)
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


def test_miff_profile_larger_than_local_policy(run_cli, tmp_path):
    path = tmp_path / 'profile.miff'
    path.write_bytes(miff_header('profile=custom') + struct.pack('>I', 128) + bytes(128) + b'\xff\0\0' * 4)
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-format', '%w,%h', str(path),
                     env=policy_env(tmp_path, 'max-profile-size', '64'))
    assert (result.exit_code, result.stdout) == (0, '2,2')
    assert 'ProfileSizeExceedsLimit' in result.stderr


@pytest.mark.parametrize('element', [0x1200, 0x1201, 0x1202, 0x1203])
def test_dicom_lut_allocation_refused_after_successful_array_read(run_cli, tmp_path, element):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    # The on-disk 16-bit array fits the policy; its expanded four-byte LUT
    # exceeds it. This reaches a different allocation for each color channel.
    size = 8 * 1024 * 1024 + 2
    path = tmp_path / 'huge-lut.dcm'
    path.write_bytes(data[:offset] + struct.pack('<HH2sHI', 0x28, element, b'OW', 0, size))
    with path.open('r+b') as stream:
        stream.truncate(size + 1024)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('fmt', ['MIFF', 'VIFF', 'WPG', 'DCM'])
def test_palette_entries_exceed_core_colormap_limit(run_cli, tmp_path, fmt):
    count = 65537
    path = tmp_path / 'palette'
    if fmt == 'MIFF':
        data = miff_header(**{'class': 'PseudoClass'}, colors=count) + bytes(count * 3)
    elif fmt == 'VIFF':
        data = bytearray(viff())[:1024]
        for field, value in ((13, 1), (14, 1), (15, 1), (16, count)):
            struct.pack_into('>I', data, 520 + field * 4, value)
        data += bytes(count)
    elif fmt == 'WPG':
        data = header(1) + record(1, 0x0b, struct.pack('<5H', 2, 2, 17, 470, 470)) + bytes(131072)
    else:
        source = dcm()
        offset = source.index(b'\xe0\x7f\x10\0')
        tag = struct.pack('<HH2sHI', 0x28, 0x1200, b'OW', 0, count * 2) + bytes(count * 2)
        data = source[:offset] + tag + source[offset:]
    path.write_bytes(data)
    result = run_cli('identify', '+ping', '-debug', 'Coder', fmt + ':' + str(path))
    assert result.exit_code == 1
    assert ('UnableToCreateColormap' if fmt == 'DCM' else 'MemoryAllocationFailed') in result.stderr


def test_mat_scanline_allocation_refused_by_policy(run_cli, tmp_path):
    path = tmp_path / 'wide.mat'
    path.write_bytes(mat_matrix('logical', dimensions=(2097153, 1)))
    result = run_cli('identify', '+ping', '-limit', 'width', 'unlimited', '-debug', 'Coder',
                     str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('frames', [1, 2, 3])
def test_mat_four_dimensional_grayscale_frames(run_cli, tmp_path, frames):
    path = tmp_path / 'gray-animation.mat'
    path.write_bytes(mat_matrix('numeric', dimensions=(4, 4, 1, frames)))
    # DimFlag=16 with a singleton third dimension imports only RedQuantum;
    # green and blue retain the white background established by the reader.
    assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == b'\0\xff\xff' * (16 * frames)
