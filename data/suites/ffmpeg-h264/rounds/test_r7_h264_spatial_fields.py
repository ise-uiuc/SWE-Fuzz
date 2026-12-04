"""Spatial direct with nonzero reference indices across MBAFF conversions."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_motion import inter_mb
from test_r3_h264_direct_refs import indexed_motion


def aff_indexed(b, kind, shape, index, mv, field_flag):
    temp = Bits()
    indexed_motion(temp, kind, shape, index, mv)
    b.s += temp.s[:1]
    if field_flag is not None:
        b.u(field_flag)
    b.s += temp.s[1:]


@pytest.mark.parametrize("layout", ["field_to_frame", "frame_to_field", "mixed"])
@pytest.mark.parametrize("index", [1, 2])
@pytest.mark.parametrize("direction", [1, 2, 3])
@pytest.mark.parametrize("colshape", [0, 3])
@pytest.mark.parametrize("direct_mb", [8, 9])
def test_spatial_direct_field_neighbors_select_nonzero_refs(run_cli, tmp_path, layout,
                                                          index, direction, colshape, direct_mb):
    stream = sps(width=3, height=3, refs=4, frame_only=False, mbaff=True)+pps(refs=3)
    for frame in range(3):
        b = header(idr=frame == 0, frame=frame, poc=2*frame, frame_only=False)
        for mb in range(18):
            if mb % 2 == 0:
                b.u(0)
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    b = header(kind=0, idr=False, frame=3, poc=8, frame_only=False)
    for mb in range(18):
        field = layout == "field_to_frame" or layout == "mixed" and mb//2 % 2 == 0
        aff_indexed(b, 0, colshape, 0, (0, 0), field if mb % 2 == 0 else None)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=4, poc=6, ref=0, spatial=True, frame_only=False)
    for mb in range(18):
        field = layout == "frame_to_field" or layout == "mixed" and mb//2 % 2 != 0
        flag = field if mb % 2 == 0 else None
        if mb == direct_mb:
            temp = Bits()
            inter_mb(temp, 1, 0, references=3)
            b.s += temp.s[:1]
            if flag is not None:
                b.u(flag)
            b.s += temp.s[1:]
        else:
            aff_indexed(b, 1, direction, index, (5, -7), flag)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96)*5,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
