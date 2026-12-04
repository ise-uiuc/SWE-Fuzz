"""Check emitted BC1/BC3 blocks against their specified decoded samples."""
import random
import struct

import pytest

from test_r5_cli_paths import success


def decoded_block(raw, compression):
    color_offset = 8 if compression == 'dxt5' else 0
    a, b, selectors = struct.unpack_from('<HHI', raw, color_offset)

    def rgb565(value):
        r, g, blue = value >> 11, (value >> 5) & 63, value & 31
        return (r << 3 | r >> 2, g << 2 | g >> 4, blue << 3 | blue >> 2)

    colors = [rgb565(a), rgb565(b)]
    if a > b or compression == 'dxt5':
        colors += [tuple((2 * x + y) // 3 for x, y in zip(*colors)),
                   tuple((x + 2 * y) // 3 for x, y in zip(*colors))]
    else:
        colors += [tuple((x + y) // 2 for x, y in zip(*colors)), (0, 0, 0)]
    alpha_selectors = 0
    if compression == 'dxt5':
        x, y = raw[:2]
        alphas = [x, y]
        if x > y:
            alphas += [((7 - i) * x + i * y) // 7 for i in range(1, 7)]
        else:
            alphas += [((5 - i) * x + i * y) // 5 for i in range(1, 5)] + [0, 255]
        alpha_selectors = int.from_bytes(raw[2:8], 'little')
    result = bytearray()
    for i in range(16):
        code = (selectors >> (2 * i)) & 3
        alpha = (alphas[(alpha_selectors >> (3 * i)) & 7] if compression == 'dxt5' else
                 0 if a <= b and code == 3 else 255)
        result += bytes((*colors[code], alpha))
    return bytes(result)


@pytest.mark.parametrize('compression', ['dxt1', 'dxt5'])
@pytest.mark.parametrize('cluster', [False, True])
@pytest.mark.parametrize('pattern', ['red', 'green', 'blue', 'diagonal', 'nearblack', 'corners', 'shuffle', 'anticorrelated', 'repeated'])
def test_dds_varied_color_endpoint_fits(run_cli, tmp_path, compression, cluster, pattern):
    rng = random.Random(19073)
    samples = []
    for i in range(16):
        if pattern in ('red', 'green', 'blue'):
            rgb = [0, 0, 0]
            rgb[['red', 'green', 'blue'].index(pattern)] = 17 * i
        elif pattern == 'diagonal':
            rgb = [17 * i] * 3
        elif pattern == 'nearblack':
            rgb = [i % 4, (i // 4) % 4, i % 3]
        elif pattern == 'corners':
            rgb = [255 * ((i >> j) & 1) for j in range(3)]
        elif pattern == 'shuffle':
            rgb = [rng.randrange(256) for _ in range(3)]
        elif pattern == 'anticorrelated':
            rgb = [17 * i, 255 - 17 * i, 0]
        else:
            rgb = [32, 96, (i % 4) * 85]
        samples.append(bytes(rgb + [[0, 85, 170, 255][i % 4]]))
    source = tmp_path / 'source.rgba'
    source.write_bytes(b''.join(samples))
    target = tmp_path / 'fitted.dds'
    success(run_cli, '-limit', 'thread', '1', '-size', '4x4', '-depth', '8', 'RGBA:' + str(source),
            '-define', 'dds:compression=' + compression, '-define', 'dds:mipmaps=0',
            '-define', 'dds:cluster-fit=' + str(cluster).lower(), '-define', 'dds:weight-by-alpha=true', target)
    encoded = target.read_bytes()
    assert encoded[:4] == b'DDS '
    assert struct.unpack_from('<II', encoded, 12) == (4, 4)
    assert encoded[84:88] == (b'DXT1' if compression == 'dxt1' else b'DXT5')
    assert len(encoded) == 128 + (8 if compression == 'dxt1' else 16)
    output = tmp_path / 'decoded.rgba'
    success(run_cli, target, '-depth', '8', 'RGBA:' + str(output))
    assert output.read_bytes() == decoded_block(encoded[128:], compression)
