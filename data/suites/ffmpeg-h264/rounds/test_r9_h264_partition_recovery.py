"""Missing residual partitions reject coded MBs while permitting later IDRs."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("kind,mbtype", [(2, 3), (2, 15), (0, 0), (1, 1)])
@pytest.mark.parametrize("threads", [1, 3])
def test_missing_residual_partition_for_coded_macroblock(run_cli, tmp_path, kind, mbtype, threads):
    good = nal(5, pcm(header()).bytes())
    a = header(kind=kind, idr=False, frame=1, poc=2).ue(0)
    if kind in (0, 1):
        a.ue(0).ue(mbtype).se(0).se(0).ue(2)  # inter CBP=1
    else:
        a.ue(mbtype).ue(0)  # I16x16 with DC and optional AC
    a.se(0)
    r = packet_cli(run_cli, tmp_path, [[good], [nal(2, a.bytes())], [good]],
                   options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert f"Missing slice data partition {'B' if kind == 2 else 'C'}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
