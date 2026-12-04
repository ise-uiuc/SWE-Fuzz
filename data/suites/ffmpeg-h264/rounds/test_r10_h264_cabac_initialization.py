"""An invalid initial arithmetic offset fails before decoding any CABAC MB."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("kind", [0, 2])
def test_cabac_initial_offset_must_be_less_than_510(run_cli, tmp_path, threads, kind):
    good = nal(5, pcm(header()).bytes())
    b = header(kind=kind, idr=False, frame=1, poc=2, cabac=True)
    while len(b.s) % 8:
        b.u(1)
    # codIRange=510. An initial nine-bit codIOffset of 511 is forbidden
    # by H.264 9.3.1.2 and rejected by ff_init_cabac_decoder().
    bad = nal(1, b.bytes(stop=False)+b"\xff\xff\xff\xff\x80")
    r = packet_cli(run_cli, tmp_path, [[good], [pps(cabac=True), bad], [pps(), good]],
                   params=(sps(), pps()), options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
    assert "Invalid data found when processing input" in r.stderr
