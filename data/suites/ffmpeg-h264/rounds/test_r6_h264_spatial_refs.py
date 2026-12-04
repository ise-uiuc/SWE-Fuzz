"""Spatial direct keeps nonzero motion when its selected ref is not index zero."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_motion import inter_mb
from test_r3_h264_direct_refs import indexed_motion


@pytest.mark.parametrize("direction", [1, 2, 3])
@pytest.mark.parametrize("ref_index", [1, 2])
@pytest.mark.parametrize("direct_mb", [4, 8])
def test_spatial_direct_nonzero_reference_indices_with_col_zero(run_cli, tmp_path,
                                                              direction, ref_index, direct_mb):
    stream = sps(width=3, height=3, refs=4) + pps(refs=3)
    for frame in range(3):
        b = header(idr=frame == 0, frame=frame, poc=2*frame)
        for _ in range(9):
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    b = header(kind=0, idr=False, frame=3, poc=8)
    for _ in range(9):
        indexed_motion(b, 0, 0, 0)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=4, poc=6, ref=0, spatial=True)
    for mb in range(9):
        if mb == direct_mb:
            inter_mb(b, 1, 0, references=3)
        else:
            indexed_motion(b, 1, direction, ref_index, (5, -7))
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48)*5,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
