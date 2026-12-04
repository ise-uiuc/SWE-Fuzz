"""Exercise each motion shape in the simple and complex pixel paths."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_weight_fields import weights
from test_r2_h264_direct import flag_for, motion


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("layout", ["progressive", "zero_qp", "field", "mixed"])
@pytest.mark.parametrize("mode", ["plain", "p", "b_explicit", "b_implicit"])
@pytest.mark.parametrize("mv", [(0, 0), (1, -3), (-32, 64)])
def test_all_weighted_and_unweighted_motion_shapes(run_cli, tmp_path, chroma, depth, layout, mode, mv):
    aff = layout in ("field", "mixed")
    bmode = mode.startswith("b")
    count = 12 if aff else 9
    stream = sps(width=3, height=2 if aff else 3, frame_only=not aff, mbaff=aff,
                 chroma=chroma, depth=depth, refs=4)
    stream += pps(weighted=mode == "p", bipred=1 if mode == "b_explicit" else 2 if mode == "b_implicit" else 0)
    b = header(frame_only=not aff)
    for index in range(count):
        if aff and index % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    frames = 1
    if bmode:
        b = header(kind=0, idr=False, frame=1, poc=8, frame_only=not aff)
        for index in range(count):
            motion(b, 0, 0, field_flag=0 if aff and index % 2 == 0 else None)
        stream += nal(1, b.bytes())
        frames += 1
        shapes = [(i, 0) for i in range(23)] + [(22, i) for i in range(1, 13)]
    else:
        shapes = [(0, 0), (1, 0), (2, 0)] + [(3, i) for i in range(4)] + [(4, 0)]
    # B frames use all partition directions; P frames use all subpartition sizes.
    step = count//2 if aff else count
    batches = [shapes[i:i+step] for i in range(0, len(shapes), step)] if bmode else [[shape]*count for shape in shapes]
    for frame, batch in enumerate(batches, 1):
        kw = dict(kind=int(bmode), idr=False, frame=2 if bmode else frame,
                  poc=frame+1 if bmode else 2*frame, ref=0 if bmode else 3,
                  spatial=False, frame_only=not aff, deblock=0,
                  qp_delta=-26-6*(depth-8) if layout == "zero_qp" else 0)
        if mode in ("p", "b_explicit"):
            kw["weights"] = weights(chroma, 2 if bmode else 1)
        b = header(**kw)
        for index in range(count):
            mbtype, sub = batch[(index//2 if aff else index) % len(batch)]
            field = flag_for(layout, index//2) if aff else False
            motion(b, int(bmode), mbtype, sub, mv, refs=2 if field else 1,
                   field_flag=field if aff and index % 2 == 0 else None)
        stream += nal(1, b.bytes(), ref=kw["ref"])
        frames += 1
    decode(run_cli, tmp_path, stream, flat_frame(48, 64 if aff else 48, chroma, depth)*frames,
           ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
