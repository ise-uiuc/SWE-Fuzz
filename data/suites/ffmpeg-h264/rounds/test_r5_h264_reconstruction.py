"""Directional lossless prediction and non-DC 8x8 reconstruction via ffmpeg."""
import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc


def put_sample(buf, index, value, depth):
    size = 1 if depth == 8 else 2
    buf[index*size:(index+1)*size] = bytes([value]) if size == 1 else struct.pack("<H", value)


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("direction", [0, 1])
@pytest.mark.parametrize("profile", [100, 244])
def test_lossless_i16_directional_dc(run_cli, tmp_path, chroma, depth, direction, profile):
    stream = sps(width=2, height=2, chroma=chroma, depth=depth, bypass=True, profile=profile)+pps()
    b = header(qp_delta=-26-6*(depth-8))
    for _ in range(3):
        pcm(b, chroma=chroma, depth=depth)
    # I16x16 vertical/horizontal; coded_block_pattern=0. The one DC
    # coefficient becomes the spatial residual at (0,0) of this macroblock.
    b.ue(1+direction)
    if chroma != 3:
        b.ue(0)
    b.se(0)
    planes = 3 if chroma == 3 else 1
    for _ in range(planes):
        cavlc(b, {0: 1}, nc=16)
    stream += nal(5, b.bytes())
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    for plane in range(planes):
        coords = ([(16, y) for y in range(16, 32)] if direction == 0 else
                  [(x, 16) for x in range(16, 32)]) if profile == 244 else [(16, 16)]
        for x, y in coords:
            put_sample(expected, plane*1024+y*32+x, (1 << (depth-1))+1, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("field", [False, True])
@pytest.mark.parametrize("level", [-1, 2])
def test_lossless_intra8_last_ac_sample(run_cli, tmp_path, chroma, depth, field, level):
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244,
                 frame_only=not field)+pps(transform=True)
    for parity in (0, 1) if field else (None,):
        b = header(frame_only=not field, field=parity, poc=parity or 0,
                   qp_delta=-26-6*(depth-8)).ue(0).u(1)
        b.s += "1"*4  # Intra8x8 DC in all four blocks.
        if chroma != 3:
            b.ue(0)
        b.ue(0 if chroma == 3 else 2).se(0)  # CBP=15
        for _ in range(3 if chroma == 3 else 1):
            for block in range(4):
                for sub in range(4):
                    # The last scan entry is raster (7,7), and belongs to
                    # the fourth interleaved CAVLC block (H.264 8.5.6).
                    cavlc(b, {15: level} if block == 3 and sub == 3 else {})
        stream += nal(5, b.bytes())
    height = 32 if field else 16
    expected = bytearray(flat_frame(16, height, chroma, depth))
    for plane in range(3 if chroma == 3 else 1):
        for y in (30, 31) if field else (15,):
            put_sample(expected, plane*16*height+y*16+15, (1 << (depth-1))+level, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""
