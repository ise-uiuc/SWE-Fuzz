"""Direct prediction with nonzero reference indices and long-term pictures."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_motion import inter_mb


def indexed_motion(b, kind, shape, index, mv=(0, 0)):
    temp = Bits()
    inter_mb(temp, kind, shape, references=3, mv=mv)
    prefix = Bits().ue(0).ue(shape)
    if kind == 0 and shape == 3:
        for _ in range(4):
            prefix.ue(0)
    count = (4 if shape == 3 else 1 if shape == 0 else 2) if kind == 0 else 2 if shape == 3 else 1
    pos = len(prefix.s)
    # Each original ref_idx=0 is the single bit Exp-Golomb code 1.
    assert temp.s[pos:pos+count] == "1"*count
    b.s += temp.s[:pos] + Bits().ue(index).s*count + temp.s[pos+count:]


@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("long_col", [False, True])
@pytest.mark.parametrize("col_index", [0, 1, 2])
@pytest.mark.parametrize("col_kind,col_shape", [(0, 0), (0, 1), (0, 3), (1, 2)])
def test_direct_prediction_with_selected_references(run_cli, tmp_path, spatial, long_col, col_index, col_kind, col_shape):
    stream = sps(width=3, height=3, refs=4)+pps(refs=3)
    for frame in range(3):
        b = header(idr=frame == 0, frame=frame, poc=2*frame)
        for _ in range(9):
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    marking = Bits().ue(6).ue(0).ue(0).s if long_col else None
    b = header(kind=col_kind, idr=False, frame=3, poc=8, marking=marking)
    for mb in range(9):
        indexed_motion(b, col_kind, col_shape, col_index, (0, 0) if mb % 2 else (1, -1))
    stream += nal(1, b.bytes())
    reorder = Bits().ue(2).ue(0).ue(3).s if long_col else None
    b = header(kind=1, idr=False, frame=4, poc=6, spatial=spatial, ref=0, reorder=reorder)
    for mb in range(9):
        if mb in (0, 1, 3, 5, 6):
            indexed_motion(b, 1, (1, 2, 3)[mb % 3], 1+mb % 2, (5, -7))
        else:
            inter_mb(b, 1, 0, references=3)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48)*5,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
