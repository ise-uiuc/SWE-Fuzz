import hashlib
import struct

import pytest

from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import compressed_mat
from test_r2_pict import shorts, longs
from test_r2_psd import flat_psd
from test_r10_layer_states import layers


@pytest.mark.parametrize('size', [0, 5, 0x7fffffff, 0xffffffff])
@pytest.mark.parametrize('ping', [False, True])
def test_psd_resource_block_offset_validation(run_cli, tmp_path, size, ping):
    resource = b'8BIM' + shorts(0x1234) + bytes(2) + longs(size) + b'1234'
    source = tmp_path / 'offset.psd'
    source.write_bytes(flat_psd(mode=3, channels=3, width=2, height=2,
                                resources=resource))
    result = run_cli('identify', '-ping' if ping else '+ping', str(source))
    assert result.exit_code == 1
    assert 'Invalid PSD resource block offset' in result.stderr


@pytest.mark.parametrize('index', [-32768, -3, 32767])
def test_psd_unknown_layer_channels_are_skipped(run_cli, tmp_path, index):
    source = tmp_path / 'unknown-channel.psd'
    source.write_bytes(layers([(2, 2)], indices=(0, 1, 2, index)))
    assert pixels(run_cli, source, tmp_path) == bytes(12) + b'\xff\0\0' * 4


@pytest.mark.parametrize('pack', ['f', 'd'])
@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('compressed', [False, True])
def test_mat_float_extrema_and_column_major_order(run_cli, tmp_path, pack, endian, compressed):
    values = [0, -1, 1, 0] * 4
    data = bytearray(mat_matrix('numeric', pack, endian))
    data[184:184 + struct.calcsize(pack) * 16] = struct.pack(endian + pack * 16, *values)
    source = tmp_path / 'extrema.mat'
    source.write_bytes(compressed_mat(data, endian) if compressed else data)
    # CalcMinMax changes minimum to -1, retaining AcquireQuantumInfo's
    # default scale of QuantumRange. Thus -1 is black; 0 and 1 clip to white.
    # MATLAB stores columns; the reader turns them into four constant rows.
    target = tmp_path / 'samples.gray'
    ok(run_cli, '-endian', 'LSB' if endian == '<' else 'MSB', 'MAT:' + str(source),
       '-depth', '8', 'GRAY:' + str(target))
    assert target.read_bytes() == bytes([255] * 4 + [0] * 4 + [255] * 8)


@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_zip_stream_crosses_input_chunk_boundaries(run_cli, tmp_path, endian):
    # SHA-256 counter blocks give fixed, incompressible byte samples.
    samples = b''.join(hashlib.sha256(i.to_bytes(4, 'big')).digest() for i in range(1024))
    data = bytearray(mat_matrix('logical', endian=endian, dimensions=(128, 256)))
    struct.pack_into(endian + 'I', data, 144, 9)  # mxUINT8, not a logical array
    data[184:184 + len(samples)] = samples
    source = tmp_path / 'chunked.mat'
    source.write_bytes(compressed_mat(data, endian))
    target = tmp_path / 'samples.gray'
    result = run_cli('MAT:' + str(source), '-depth', '8', 'GRAY:' + str(target),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    assert target.read_bytes() == bytes(samples[x * 128 + y]
                                        for y in range(128) for x in range(256))
