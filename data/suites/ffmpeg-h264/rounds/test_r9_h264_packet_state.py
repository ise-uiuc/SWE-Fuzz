"""In-band parameter sets and inconsistent fields through the public CLI."""
import pytest

from test_r1_h264_syntax import Bits, header, nal, pcm, pps, sps
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("kind", [7, 8])
def test_inband_parameter_storage_limit(run_cli, tmp_path, kind):
    good = nal(5, pcm(header()).bytes())
    unit = (sps() if kind == 7 else pps()) + b"\x55"*4200 + b"\x80"
    r = packet_cli(run_cli, tmp_path, [[good], [unit, sps(), pps(), good], [good]])
    assert r.exit_code == 0, r.stderr
    assert f"Truncating likely oversized {'SPS' if kind == 7 else 'PPS'}" in r.stderr
    assert ("3 frames decoded; 0 decode errors" if kind == 7 else
            "2 frames decoded; 1 decode errors") in r.stderr


@pytest.mark.parametrize("depth", [11, 13])
def test_inband_unsupported_depth_pps(run_cli, tmp_path, depth):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [sps(depth=depth), pps()],
                                      [sps(), pps(), good]])
    assert r.exit_code == 0, r.stderr
    assert f"Unimplemented luma bit depth={depth}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("parity", [0, 1])
@pytest.mark.parametrize("first_ref", [0, 3])
@pytest.mark.parametrize("threads", [1, 3])
def test_complementary_fields_require_equal_reference_status(run_cli, tmp_path,
                                                            parity, first_ref, threads):
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    fields = []
    for field, ref in ((parity, first_ref), (parity ^ 1, 3-first_ref)):
        fields.append(nal(1, pcm(header(idr=False, frame=1, poc=2+field,
                                       frame_only=False, field=field, ref=ref)).bytes(), ref=ref))
    r = packet_cli(run_cli, tmp_path, [[good], *[[f] for f in fields], [good]],
                   params=(sps(frame_only=False), pps()), height=32,
                   options=("-threads", str(threads), "-flags2", "+showall"))
    assert r.exit_code == 0, r.stderr
    assert "Found reference and non-reference fields in the same frame" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_decreasing_poc_exceeds_reorder_history(run_cli, tmp_path, threads):
    packets = []
    for frame in range(20):
        b = header(idr=frame == 0, frame=frame, poc=-2*frame)
        packets.append([nal(5 if frame == 0 else 1, pcm(b).bytes())])
    r = packet_cli(run_cli, tmp_path, packets, options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    # idr() initializes prev_poc_msb to 1<<16 before the four-bit wrap.
    assert "Invalid POC 65504<65506" in r.stderr
    assert "20 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("delta", [-129, 128])
def test_inband_pps_scaling_list_delta_outside_signed_byte(run_cli, tmp_path, delta):
    good = nal(5, pcm(header()).bytes())
    bad = pps(scaling=Bits().u(1).se(delta).s)
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [pps(), good]])
    assert r.exit_code == 0, r.stderr
    assert f"delta scale {delta} is invalid" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
