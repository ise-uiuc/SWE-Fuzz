"""Neutral samples make every partition and weighting mode exactly checkable."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_weight_fields import weights
from test_r2_h264_direct import flag_for, motion


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("layout", ["progressive", "field", "mixed"])
@pytest.mark.parametrize("mode", ["plain", "p", "luma", "b_explicit", "b_implicit"])
@pytest.mark.parametrize("gray", [False, True])
def test_gray_and_luma_weighted_partitions(run_cli, tmp_path, chroma, depth, layout, mode, gray):
    aff = layout != "progressive"
    count = 12 if aff else 9
    bmode = mode.startswith("b")
    stream = sps(width=3, height=2 if aff else 3, frame_only=not aff,
                 mbaff=aff, chroma=chroma, depth=depth, refs=4)
    stream += pps(weighted=mode in ("p", "luma"),
                  bipred=1 if mode == "b_explicit" else 2 if mode == "b_implicit" else 0)
    b = header(frame_only=not aff)
    for i in range(count):
        if aff and i % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    frames = 1
    if bmode:
        b = header(kind=0, idr=False, frame=1, poc=8, frame_only=not aff)
        for i in range(count):
            motion(b, 0, 0, field_flag=0 if aff and i % 2 == 0 else None)
        stream += nal(1, b.bytes())
        frames += 1
    shapes = ([(i, 0) for i in range(23)] + [(22, i) for i in range(1, 13)]
              if bmode else [(0, 0), (1, 0), (2, 0)] + [(3, i) for i in range(4)] + [(4, 0)])
    step = count // 2 if aff else count
    for frame, start in enumerate(range(0, len(shapes), step), 1):
        batch = shapes[start:start+step]
        kw = dict(kind=int(bmode), idr=False, frame=2 if bmode else frame,
                  poc=frame+1 if bmode else 2*frame, ref=0 if bmode else 3,
                  spatial=False, frame_only=not aff, deblock=0)
        if mode in ("p", "luma", "b_explicit"):
            kw["weights"] = weights(chroma, 2 if bmode else 1, mode != "luma")
        b = header(**kw)
        for i in range(count):
            mbtype, sub = batch[(i // 2 if aff else i) % len(batch)]
            field = flag_for(layout, i // 2) if aff else False
            motion(b, int(bmode), mbtype, sub, (1, -3), refs=2 if field else 1,
                   field_flag=field if aff and i % 2 == 0 else None)
        stream += nal(1, b.bytes(), ref=kw["ref"])
        frames += 1
    options = ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode")
    if gray:
        options += ("-flags", "+gray")
    decode(run_cli, tmp_path, stream, flat_frame(48, 64 if aff else 48, chroma, depth)*frames, options)
