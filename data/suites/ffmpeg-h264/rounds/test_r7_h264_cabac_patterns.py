"""All luma coded-block-pattern flags with independently empty 4x4 blocks."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_intra_modes import ORDER


@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 10), (3, 8), (3, 10)])
@pytest.mark.parametrize("mask", range(16))
def test_cabac_empty_residual_luma_patterns(run_cli, tmp_path, chroma, depth, mask):
    c = Cabac().bin(3, 0)
    for _ in range(16):
        c.bin(68, 1)
    if chroma != 3:
        c.bin(64, 0)
    ctx = (0, int(not (mask & 1)), 2*int(not (mask & 1)),
           int(not (mask & 4))+2*int(not (mask & 2)))
    for group in range(4):
        c.bin(73+ctx[group], bool(mask & (1 << group)))
    if chroma != 3:
        c.bin(77, 0)
    if mask:
        c.bin(60, 0)
        for plane in range(3 if chroma == 3 else 1):
            for block, raster in enumerate(ORDER):
                if mask & (1 << (block//4)):
                    x, y = raster % 4, raster//4
                    c.bin((93, 468, 480)[plane]+int(x == 0)+2*int(y == 0), 0)
    stream = sps(chroma=chroma, depth=depth)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth),
               ("-err_detect", "explode"))
    assert r.stderr == ""
