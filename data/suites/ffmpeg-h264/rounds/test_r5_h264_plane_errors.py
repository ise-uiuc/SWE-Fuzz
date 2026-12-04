"""Errors in each residual plane and truncated multi-byte SEI headers."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("plane", [1, 2])
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("mode", ["i16", "i4"])
def test_444_invalid_residual_after_valid_luma(run_cli, tmp_path, plane, depth, mode):
    params = (sps(chroma=3, depth=depth), pps())
    good = nal(5, pcm(header(), chroma=3, depth=depth).bytes())
    b = header(idr=False, frame=1, poc=2).ue(3 if mode == "i16" else 0)
    if mode == "i4":
        b.s += "1"*16
        b.ue(10)
    b.se(0)
    for _ in range(plane*(1 if mode == "i16" else 4)):
        cavlc(b, {})
    b.s += "0"*40  # No coeff_token codeword has this prefix.
    r = packet_cli(run_cli, tmp_path, [[good], [nal(1, b.bytes())], [good]], params=params)
    assert r.exit_code == 0, r.stderr
    assert "corrupted macroblock 0 0 (total_coeff=-1)" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("payload", [b"\xff"*4, b"\x06"+b"\xff"*4])
@pytest.mark.parametrize("late", [False, True])
def test_sei_extended_header_missing_terminator(run_cli, tmp_path, payload, late):
    good = nal(5, pcm(header()).bytes())
    # No stop bit: all bytes remaining in this NAL are extension bytes.
    bad = nal(6, payload, ref=0)
    packet = [good, bad] if late else [bad, good]
    r = packet_cli(run_cli, tmp_path, [[good], packet, [good]],
                   options=("-threads", "3", "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    assert "Decoding error: Invalid data found when processing input" in r.stderr
