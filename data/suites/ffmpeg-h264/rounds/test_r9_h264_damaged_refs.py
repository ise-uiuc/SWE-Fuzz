"""Direct prediction from a partially decoded MBAFF reference picture."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r2_h264_direct import motion
from test_r3_h264_packets import matroska


@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("direct_shape", [0, 22])
@pytest.mark.parametrize("threads", [1, 3])
def test_direct_prediction_after_bottom_mb_of_reference_pair_is_damaged(run_cli, tmp_path,
                                                                      spatial, direct_shape, threads):
    params = (sps(width=2, frame_only=False, mbaff=True, refs=4), pps())
    b = header(frame_only=False)
    for mb in range(4):
        if mb % 2 == 0:
            b.u(0)
        pcm(b)
    good = nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=8, frame_only=False)
    for mb in range(3):
        motion(b, 0, 0, refs=2, field_flag=1 if mb % 2 == 0 else None)
    # The field-coded top MB exists, but this bottom MB has no valid type.
    b.ue(0).ue(31)
    damaged = nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=2, poc=4, ref=0,
               spatial=spatial, frame_only=False)
    for mb in range(4):
        motion(b, 1, 3 if mb < 2 else direct_shape, mv=(4, 4) if mb < 2 else (0, 0),
               refs=2, field_flag=1 if mb % 2 == 0 else None)
    direct = nal(1, b.bytes(), ref=0)
    src = tmp_path / "damaged-reference.mkv"
    src.write_bytes(matroska([[good], [damaged], [direct], [good]],
                             params=params, width=32, height=32))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-thread_type", "frame", "-enable_er", "0", "-flags", "+output_corrupt",
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "mb_type 26 in P slice too large at 1 1" in r.stderr, r.stderr
    assert "4 frames decoded; 0 decode errors" in r.stderr, r.stderr
