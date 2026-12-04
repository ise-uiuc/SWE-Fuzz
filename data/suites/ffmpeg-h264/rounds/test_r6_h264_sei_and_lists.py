"""Short byte-oriented SEI payloads and list modification bounds via ffmpeg."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("payload", [
    b"", b"\x00", b"\x00\x02", b"\x00\x02\x12",
    b"\x00\x03", b"\x00\x03\x12", b"\x00\x00\xff",
    b"\x00\x00\xff\xff", b"\x00\x00\xff\xff\xff",
    b"\x01", b"\x01\x00", b"\x01\x00\x12",
])
def test_short_green_metadata_defaults_missing_bytes_to_zero(run_cli, tmp_path, payload):
    stream = sps() + pps() + sei(56, payload) + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(),
               ("-loglevel", "debug", "-debug", "green_metadata"))
    kind = payload[0] if payload else 0
    assert f"green_metadata_type: {kind}" in r.stderr
    if kind == 1:
        # bytestream2_get_be16 reads neither byte when fewer than two remain.
        assert "xsd_metric_value: 0.000000" in r.stderr
    else:
        period = payload[1] if len(payload) > 1 else 0
        if period in (2, 3):
            label = "seconds" if period == 2 else "pictures"
            assert f"green_metadata_num_{label}: 0" in r.stderr
        else:
            metrics = ["1.000000" if index < len(payload) and payload[index] == 255
                       else "0.000000" for index in range(2, 6)]
            assert "SEI GREEN Complexity Metrics: " + " ".join(metrics) in r.stderr


@pytest.mark.parametrize("kind", [0, 1])
@pytest.mark.parametrize("threads", [1, 3])
def test_reference_list_modifications_exceed_active_count(run_cli, tmp_path, kind, threads):
    good = nal(5, pcm(header()).bytes())
    # num_ref_idx_lX_active_minus1 is zero, so only one modification
    # can precede modification_of_pic_nums_idc=3 (H.264 7.4.3.1).
    reorder = Bits().ue(0).ue(0).ue(0).ue(0).ue(3).s
    bad = nal(1, header(kind=kind, idr=False, frame=1, poc=2,
                        reorder=reorder).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]],
                   options=("-threads", str(threads), "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    assert "reference count overflow" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("code", [0, 1])
@pytest.mark.parametrize("fields", [False, True])
def test_reordering_difference_exceeds_max_pic_num(run_cli, tmp_path, code, fields):
    params = (sps(frame_only=not fields), pps())
    b = header(frame_only=not fields)
    for _ in range(2 if fields else 1):
        pcm(b)
    good = nal(5, b.bytes())
    reorder = Bits().ue(code).ue(32 if fields else 16).ue(3).s
    bad = nal(1, header(kind=0, idr=False, frame=1, poc=2,
                        frame_only=not fields, field=0 if fields else None,
                        reorder=reorder).ue(1).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]], params=params,
                   height=32 if fields else 16)
    assert r.exit_code == 0, r.stderr
    assert "abs_diff_pic_num overflow" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
