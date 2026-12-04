"""SPS limits and parameter-set recovery through the command line."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r3_h264_packets import packet_cli


def baseline_poc_prefix():
    return Bits().u(66, 8).u(0, 8).u(30, 8).ue(0).ue(0).ue(1).u(0)


def invalid_signed_code(b):
    # A missing Exp-Golomb delimiter makes get_ue_golomb_long return
    # UINT32_MAX, which get_se_golomb_long maps to INT32_MIN.
    b.s += "0"*96
    return nal(7, b.bytes())


def malformed_sets():
    return [
        (invalid_signed_code(baseline_poc_prefix()),
         "offset_for_non_ref_pic or offset_for_top_to_bottom_field is out of range"),
        (invalid_signed_code(baseline_poc_prefix().se(0)),
         "offset_for_non_ref_pic or offset_for_top_to_bottom_field is out of range"),
        (invalid_signed_code(baseline_poc_prefix().se(0).se(0).ue(1)),
         "offset_for_ref_frame is out of range"),
        (sps(width=8190, height=8190), "mb_width/height overflow"),
    ] + [(sps(crop=tuple((1 << 30) if i == j else 0 for i in range(4))),
          "crop values invalid") for j in range(4)]


@pytest.mark.parametrize("bad,message", malformed_sets())
def test_parameter_set_integer_overflows(run_cli, tmp_path, bad, message):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [sps(), pps(), good]])
    assert r.exit_code == 0, r.stderr
    assert message in r.stderr


@pytest.mark.parametrize("chroma,depth", [(0, 8), (1, 10), (2, 8), (3, 12)])
@pytest.mark.parametrize("strict", ["strict", "normal"])
def test_no_reference_sps_and_strict_delay(run_cli, tmp_path, chroma, depth, strict):
    stream = sps(chroma=chroma, depth=depth, refs=0) + pps()
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth),
               ("-strict", strict, "-debug", "pict", "-loglevel", "debug"))
    assert "poc:0 ref:0 1x1 FRM" in r.stderr


@pytest.mark.parametrize("chroma", [0, 1, 2, 3])
@pytest.mark.parametrize("crop", [(15, 0, 0, 0), (0, 15, 0, 0), (0, 0, 15, 0), (0, 0, 0, 15)])
def test_ignorecrop_accepts_outside_rectangle(run_cli, tmp_path, chroma, crop):
    stream = sps(chroma=chroma, crop=crop)+pps()+nal(5, pcm(header(), chroma=chroma).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma),
               ("-flags2", "+ignorecrop", "-loglevel", "debug"))
    assert "discarding sps cropping, original values are" in r.stderr
