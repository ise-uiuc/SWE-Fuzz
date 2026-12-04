"""Residual prefix boundaries and sample conversion with transform bypass. Round four."""
import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("level", [16, -16, 17, -17])
def test_cavlc_first_level_suffix_one_prefix_fourteen(run_cli, tmp_path, depth, level):
    stream = sps(depth=depth, bypass=True, profile=244)+pps()
    stream += nal(5, pcm(header(), depth=depth).bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, qp_delta=-26-6*(depth-8))
    b.ue(0).ue(0).se(0).se(0).ue(2).se(0)
    cavlc(b, {i: level for i in range(16)})
    cavlc(b, {}, nc=16)
    cavlc(b, {}, nc=16)
    cavlc(b, {})
    stream += nal(1, b.bytes())
    expected = bytearray(flat_frame(depth=depth))
    size = 1 if depth == 8 else 2
    sample = (1 << (depth-1))+level
    for y in range(4):
        for x in range(4):
            off = (y*16+x)*size
            expected[off:off+size] = bytes([sample]) if size == 1 else struct.pack("<H", sample)
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)+bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("block", ["dc", "ac"])
@pytest.mark.parametrize("exponent", [22, 23, 24, 25])
def test_cabac_residual_bypass_prefix_cap(run_cli, tmp_path, depth, block, exponent):
    c = Cabac(qp=0)
    c.bin(3, block == "dc")
    if block == "dc":
        c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
    else:
        for _ in range(16):
            c.bin(68, 1)
    c.bin(64, 0)
    if block == "ac":
        for ctx, bit in ((73, 1), (73, 0), (73, 0), (76, 0)):
            c.bin(ctx, bit)
        c.bin(77, 0)
    c.bin(60, 0)
    residual_cabac(c, {0: (1 << exponent)+14}, cat=0 if block == "dc" else 2,
                   ctx=88 if block == "dc" else 96)
    if block == "ac":
        c.bin(96, 0).bin(96, 0).bin(93, 0)
    stream = sps(depth=depth, bypass=True, profile=244)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    if block == "ac" and exponent > 23:
        # The capped prefix leaves excess bits before the next coded-block
        # flags. With explode enabled, this malformed picture is rejected.
        src, dst = tmp_path / "oversized.264", tmp_path / "rejected.yuv"
        src.write_bytes(stream)
        r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "1",
                    "-err_detect", "explode", "-f", "h264", "-i", str(src),
                    "-map", "0:v:0", "-fps_mode", "passthrough", "-c:v", "rawvideo",
                    "-threads", "1", "-f", "rawvideo", "-y", str(dst))
        assert r.exit_code == 69, r.stderr
        assert "error while decoding MB 0 0" in r.stderr
        assert "Error submitting packet to decoder: Invalid data found when processing input" in r.stderr
        assert dst.read_bytes() == b""
        return
    # STORE_BLOCK caps its bypass prefix at 23. These powers of two leave
    # zero low bits, so the retained coefficient is 14 modulo 65536.
    expected = bytearray(flat_frame(depth=depth))
    sample = (1 << (depth-1))+14
    expected[:1 if depth == 8 else 2] = bytes([sample]) if depth == 8 else struct.pack("<H", sample)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""
