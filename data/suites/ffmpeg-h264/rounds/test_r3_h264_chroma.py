"""Chroma DC dequantization and directional lossless reconstruction."""
import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc, residual_cabac
from test_r1_h264_cabac import Cabac, cabac_slice


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2) for d in (8, 10)])
@pytest.mark.parametrize("levels", [(16, -16), (0, 16), (16, 0)])
def test_chroma_dc_integer_transform(run_cli, tmp_path, coding, chroma, depth, levels):
    b = header()
    if coding == "cavlc":
        b.ue(7).ue(0).se(0)
        cavlc(b, {})
        for value in levels:
            cavlc(b, {0: value} if value else {}, maxcoeff=4*chroma)
        payload = b.bytes()
    else:
        c = Cabac()
        c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 0).bin(9, 1).bin(10, 0)
        c.bin(64, 0).bin(60, 0).bin(88, 0)
        for value in levels:
            residual_cabac(c, {0: value} if value else {}, cat=3, ctx=100, maxcoeff=4*chroma)
        payload = cabac_slice(b, c)
    stream = sps(chroma=chroma, depth=depth) + pps(cabac=coding == "cabac") + nal(5, payload)
    size = 1 if depth == 8 else 2
    midpoint = 1 << (depth-1)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    qp = 26+6*(depth-8)+(3 if chroma == 2 else 0)
    qmul = (10, 11, 13, 14, 16, 18)[qp % 6]*16*(1 << (qp//6+2))
    for plane, level in enumerate(levels):
        dc = (level*qmul+128) >> 8 if chroma == 2 else (level*qmul) >> 7
        sample = midpoint+((dc+32) >> 6)
        packed = bytes([sample]) if size == 1 else struct.pack("<H", sample)
        start = (256+plane*64*chroma)*size
        expected[start:start+64*chroma*size] = packed*(64*chroma)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2) for d in (8, 10)])
@pytest.mark.parametrize("direction", [1, 2])
def test_lossless_chroma_directional_residual(run_cli, tmp_path, chroma, depth, direction):
    stream = sps(width=2, height=2, chroma=chroma, depth=depth, bypass=True, profile=244)+pps()
    b = header(qp_delta=-26-6*(depth-8))
    for _ in range(3):
        pcm(b, chroma=chroma, depth=depth)
    b.ue(7).ue(direction).se(0)
    cavlc(b, {}, nc=16)
    for _ in range(2):
        cavlc(b, {0: 1}, maxcoeff=4*chroma)
    stream += nal(5, b.bytes())
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    size = 1 if depth == 8 else 2
    plane_height = 16*chroma
    for plane in range(2):
        start = 1024+plane*16*plane_height
        for y in range(8*chroma if direction == 2 else 1):
            for x in range(8 if direction == 1 else 1):
                off = (start+(8*chroma+y)*16+8+x)*size
                value = (1 << (depth-1))+1
                expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("deblock", [0, 2])
@pytest.mark.parametrize("thread_type", ["frame", "slice"])
def test_cavlc_8x8_inter_deblocking_neighbors(run_cli, tmp_path, depth, deblock, thread_type):
    stream = sps(width=3, height=3, depth=depth) + pps(transform=True)
    b = header(deblock=deblock)
    for _ in range(9):
        pcm(b, depth=depth)
    stream += nal(5, b.bytes())
    for first in (0, 3, 6):
        b = header(kind=0, idr=False, frame=1, poc=2, first=first, deblock=deblock)
        for _ in range(3):
            b.ue(0).ue(0).se(0).se(0).ue(11).u(1).se(0)
            for _ in range(16):
                cavlc(b, {})
        stream += nal(1, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(48, 48, depth=depth)*2,
           ("-threads", "3", "-thread_type", thread_type, "-err_detect", "explode"))
