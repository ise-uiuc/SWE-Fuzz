"""CLI recovery, reference-field parity, and packet edge cases."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei
from test_r3_h264_packets import packet_cli
from test_r7_h264_reference_extremes import cycle_sps


def test_q264_signature_packet_is_ignored(run_cli, tmp_path):
    b = header().ue(0)
    b.s += "1"*16
    b.ue(0).ue(3)
    good = nal(5, b.bytes())
    # A one-byte NAL length of ASCII Q (81) followed by type 18 (ASCII 2).
    # The decoder recognizes the original packet's Q264 signature.
    r = packet_cli(run_cli, tmp_path, [[good], b"Q264"+b"\xff"*78, [good]],
                   length_size=1)
    assert r.exit_code == 0, r.stderr
    assert "Unknown NAL code: 18" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("long", [False, True])
@pytest.mark.parametrize("first_parity", [0, 1])
def test_reorder_requests_absent_complementary_reference_field(run_cli, tmp_path, long, first_parity):
    params = (sps(frame_only=False, refs=4), pps())
    b = header(frame_only=False)
    good = nal(5, pcm(pcm(b)).bytes())
    first = nal(5, pcm(header(frame_only=False, field=first_parity,
                             poc=first_parity, long_idr=long)).bytes())
    # Both short and long picture numbers use bit zero to select parity
    # relative to the current field. Select the missing opposite field.
    reorder = Bits().ue(2).ue(0).ue(3).s if long else Bits().ue(0).ue(2).ue(3).s
    missing = nal(1, header(kind=0, idr=False, frame=1, poc=2+first_parity,
                            frame_only=False, field=first_parity,
                            reorder=reorder).ue(1).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [first], [missing], [good]],
                   params=params, height=32)
    assert r.exit_code == 0, r.stderr
    assert "reference picture missing during reorder" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("noref_gray", [0, 1])
def test_b_slice_gray_reference_replacement_uses_other_list(run_cli, tmp_path, noref_gray):
    stream = sps(refs=4)+pps()
    stream += nal(1, header(kind=0, idr=False, frame=4, poc=8).ue(1).bytes())
    stream += nal(1, pcm(header(idr=False, frame=5, poc=10)).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=6, poc=9,
                            ref=0, override=4).ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-flags2", "+showall", "-skip_gray", "0", "-noref_gray", str(noref_gray),
                "-loglevel", "debug"))
    assert "3 frames decoded; 0 decode errors" in r.stderr
    if noref_gray:
        assert "replacement of gray gap frame" in r.stderr
    else:
        assert "replacement of gray gap frame" not in r.stderr


@pytest.mark.parametrize("skip", ["noref", "bidir"])
def test_reference_b_slice_obeys_skip_frame(run_cli, tmp_path, skip):
    stream = sps(refs=4)+pps()+nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=2).ue(1).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*(3 if skip == "noref" else 2),
               ("-skip_frame", skip, "-err_detect", "explode"))
    assert r.stderr == ""


def test_recovery_sei_allows_nonidr_through_keyframe_filter(run_cli, tmp_path):
    stream = sps()+pps()+nal(5, pcm(header()).bytes())
    stream += sei(6, Bits().ue(0).u(1).u(0).u(0, 2).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=2, poc=4)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2,
               ("-skip_frame", "nokey", "-err_detect", "explode"))
    assert r.stderr == ""


def test_picture_order_cycle_exceeds_signed_integer(run_cli, tmp_path):
    params = (cycle_sps(2147483647), pps())
    good = nal(5, pcm(header(poc_type=2)).bytes())
    first = nal(1, pcm(header(idr=False, frame=1, poc_type=2)).bytes())
    overflow = nal(1, pcm(header(idr=False, frame=2, poc_type=2)).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [first], [overflow], [good]], params=params)
    assert r.exit_code == 0, r.stderr
    assert "decode_slice_header error" in r.stderr
    assert "3 frames decoded; 1 decode errors" in r.stderr
