import struct

import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac
from test_r1_h264_sei import sei, vui


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("block,bypass", [(4, False), (8, False), (4, True), (8, True)])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
def test_inter_residual_reconstruction(run_cli, tmp_path, coding, block, bypass, chroma, depth):
    qp_delta = -26-6*(depth-8) if bypass else 0
    stream = sps(chroma=chroma, depth=depth, bypass=bypass)
    stream += pps(cabac=False, transform=block == 8)
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    stream += pps(cabac=coding == "cabac", transform=block == 8)
    b = header(kind=0, idr=False, frame=1, poc=2, qp_delta=qp_delta, cabac=coding == "cabac")
    if coding == "cavlc":
        b.ue(0).ue(0).se(0).se(0).ue(1 if chroma == 3 else 2)
        if block == 8:
            b.u(1)
        b.se(0)
        for _ in range(3 if chroma == 3 else 1):
            cavlc(b, {0: 16})
            for _ in range(3):
                cavlc(b, {})
        payload = b.bytes()
    else:
        c = Cabac(0, qp=0 if bypass else 26)
        c.bin(11, 0).bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
        for ctx, bit in [(73, 1), (73, 0), (73, 0), (76, 0)]:
            c.bin(ctx, bit)
        if chroma != 3:
            c.bin(77, 0)
        if block == 8:
            c.bin(399, 1)
        c.bin(60, 0)
        for plane in range(3 if chroma == 3 else 1):
            if block == 8:
                residual_cabac(c, {0: 16}, cat=(5, 9, 13)[plane], ctx=(1012, 1016, 1020)[plane],
                               cbf=chroma == 3, maxcoeff=64)
            else:
                base = (93, 468, 480)[plane]
                residual_cabac(c, {0: 16}, cat=(2, 8, 12)[plane], ctx=base)
                c.bin(base+1, 0).bin(base+2, 0).bin(base, 0)
        payload = cabac_slice(b, c)
    stream += nal(1, payload)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    # Inverse transform of a DC coefficient is constant across its block.
    qmul = (13 if block == 4 else 26)*16*(1 << ((6 if block == 4 else 4)+depth-8))
    delta = 16 if bypass else (((16*qmul+32) >> 6)+32) >> 6
    for plane in range(3 if chroma == 3 else 1):
        for y in range(1 if bypass else block):
            for x in range(1 if bypass else block):
                off = (plane*256+y*16+x)*size
                value = (1 << (depth-1)) + delta
                expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)+bytes(expected), ("-err_detect", "explode"))


@pytest.mark.parametrize("chroma", [1, 2])
@pytest.mark.parametrize("depth", [8, 10, 12])
def test_cabac_all_chroma_dc_coefficients(run_cli, tmp_path, chroma, depth):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 0).bin(9, 1).bin(10, 0)
    c.bin(64, 0).bin(60, 0).bin(88, 0)
    for _ in range(2):
        c.bin(100, 1)
        for i in range(4*chroma-1):
            offset = [0, 0, 1, 1, 2, 2, 2][i] if chroma == 2 else i
            c.bin(149+offset, 1).bin(210+offset, 0)
        for i in range(4*chroma):
            c.bin(257 + min(i+1, 4), 0).bypass(0)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for plane in range(2):
        start = 256+plane*64*chroma
        for y in range(0, 8*chroma, 4):
            for x in (0, 4):
                off = (start+y*8+x)*size
                value = (1 << (depth-1))+1
                expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))


@pytest.mark.parametrize("depth", [8, 9, 10, 12, 14])
@pytest.mark.parametrize("chroma", [1, 2, 3])
@pytest.mark.parametrize("rgb,full_range", [(False, True), (True, False)])
def test_vui_color_pixel_formats(run_cli, tmp_path, depth, chroma, rgb, full_range):
    b = Bits().u(1).u(255, 8).u(2, 16).u(3, 16).u(1).u(1)
    b.u(1).u(5, 3).u(full_range).u(1).u(1, 8).u(13, 8).u(0 if rgb else 1, 8)
    b.u(1).ue(2).ue(2).u(0).u(0).u(0).u(0).u(0)
    stream = sps(chroma=chroma, depth=depth, vui=b.s) + pps()
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth), ("-loglevel", "debug"))
    suffix = "" if depth == 8 else str(depth)+"le"
    fmt = "gbrp"+suffix if rgb and chroma == 3 else "yuv"+("j" if full_range and depth == 8 else "")+str((420, 422, 444)[chroma-1])+"p"+suffix
    assert "pix_fmt: " + fmt in r.stderr


@pytest.mark.parametrize("field", [0, 1])
def test_unpaired_field_waits_for_second_field(run_cli, tmp_path, field):
    stream = sps(frame_only=False) + pps()
    stream += nal(5, pcm(header(frame_only=False, field=field)).bytes())
    # h264_field_start selects output only after the second field arrives.
    r = decode(run_cli, tmp_path, stream, b"", ("-loglevel", "debug", "-flags", "+output_corrupt"))
    assert "0 frames decoded; 0 decode errors" in r.stderr


def test_invalid_picture_timing_structure(run_cli, tmp_path):
    stream = sps(vui=vui()) + pps() + sei(1, Bits().u(0, 10).u(9, 4).bytes())
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame())
    assert "Error processing a picture timing SEI" in r.stderr
