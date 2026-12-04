"""Random access heuristics with distinct default L0 and L1 reference counts."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, sps
from test_r1_h264_sei import vui


@pytest.mark.parametrize("l0,l1", [(1, 1), (1, 2), (2, 1), (2, 2)])
@pytest.mark.parametrize("reorder", [0, 2])
def test_intra_sequence_with_asymmetric_default_refs(run_cli, tmp_path, l0, l1, reorder):
    # H.264 PPS num_ref_idx_l0/l1_default_active_minus1 are independent.
    p = Bits().ue(0).ue(0).u(0).u(0).ue(0).ue(l0-1).ue(l1-1)
    p.u(0).u(0, 2).se(0).se(0).se(0).u(1).u(0).u(0)
    stream = sps(refs=4, vui=vui(False, False, reorder=reorder))+nal(8, p.bytes())
    for frame in range(6):
        b = header(idr=frame == 0, frame=frame, poc=2*frame)
        stream += nal(5 if frame == 0 else 1, pcm(b).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*6, ("-err_detect", "explode"))
    assert r.stderr == ""
