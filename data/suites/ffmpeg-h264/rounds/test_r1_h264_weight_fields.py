import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_motion import inter_mb


def weights(chroma, lists, chroma_weight=True):
    b = Bits().ue(1)
    if chroma:
        b.ue(1)
    for _ in range(lists):
        b.u(1).se(1).se(64)
        if chroma:
            b.u(chroma_weight)
            if chroma_weight:
                b.se(1).se(64).se(1).se(64)
    return b.s


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("mode", ["p", "b_explicit", "b_implicit", "gray", "luma"])
def test_weighted_motion(run_cli, tmp_path, chroma, depth, mode):
    stream = sps(chroma=chroma, depth=depth, width=2, height=2)
    stream += pps(weighted=mode in ("p", "gray", "luma"), bipred=1 if mode == "b_explicit" else 2 if mode == "b_implicit" else 0)
    b = header()
    for _ in range(4):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    bmode = mode.startswith("b")
    if bmode:
        stream += nal(1, header(kind=0, idr=False, frame=1, poc=8).ue(4).bytes())
    for index, (mb_type, sub) in enumerate([(0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (3, 2), (3, 3)]):
        kw = dict(kind=1 if bmode else 0, idr=False, frame=2 if bmode else index+1,
                  poc=index+1 if bmode else 2*(index+1), ref=0 if bmode else 3)
        if mode != "b_implicit":
            kw["weights"] = weights(chroma, 2 if bmode else 1, mode != "luma")
        b = header(**kw)
        for _ in range(4):
            inter_mb(b, 1 if bmode else 0, (3 if mb_type == 0 else 20 if mb_type == 1 else 21 if mb_type == 2 else 22) if bmode else mb_type,
                     (3 if sub == 0 else 8 if sub == 1 else 9 if sub == 2 else 12) if bmode else sub, (1, -3))
        stream += nal(1, b.bytes(), ref=kw["ref"])
    options = ("-threads", "2", "-thread_type", "frame", "-err_detect", "explode")
    if mode == "gray" or (mode == "b_explicit" and chroma == 0):
        options += ("-flags", "+gray")
    decode(run_cli, tmp_path, stream, flat_frame(32, 32, chroma, depth) * (9 if bmode else 8), options)


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("mode", ["field", "mbaff_frame", "mbaff_field"])
def test_interlaced_pcm_and_prediction(run_cli, tmp_path, chroma, depth, mode):
    mbaff = mode != "field"
    stream = sps(chroma=chroma, depth=depth, frame_only=False, mbaff=mbaff) + pps()
    if not mbaff:
        for field in (0, 1):
            b = header(frame_only=False, field=field, poc=field)
            stream += nal(5, pcm(b, chroma=chroma, depth=depth).bytes())
        for frame in (1, 2):
            for field in (0, 1):
                b = header(kind=0, idr=False, frame=frame, poc=2*frame+field,
                           frame_only=False, field=field)
                stream += nal(1, b.ue(1).bytes())
    else:
        b = header(frame_only=False)
        b.u(mode == "mbaff_field")
        pcm(b, chroma=chroma, depth=depth)
        pcm(b, chroma=chroma, depth=depth)
        stream += nal(5, b.bytes())
        for frame in (1, 2):
            b = header(kind=0, idr=False, frame=frame, poc=2*frame, frame_only=False)
            # Explicit PCM in a P slice to exercise both field and frame MB reconstruction.
            b.ue(0).u(mode == "mbaff_field").ue(30).align()
            for _ in range((256, 384, 512, 768)[chroma]):
                b.u(1 << (depth-1), depth)
            pcm(b, kind=0, chroma=chroma, depth=depth)
            stream += nal(1, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(16, 32, chroma, depth)*3,
           ("-threads", "1" if mode == "field" else "2", "-thread_type", "frame", "-err_detect", "explode"))


@pytest.mark.parametrize("flags", [(), ("-flags2", "+ignorecrop")])
def test_sps_cropping(run_cli, tmp_path, flags):
    stream = sps(width=2, height=2, crop=(1, 2, 1, 2)) + pps()
    b = header()
    for _ in range(4):
        pcm(b)
    stream += nal(5, b.bytes())
    size = 32 if flags else 26  # crop units are 2x2 for progressive 4:2:0
    decode(run_cli, tmp_path, stream, flat_frame(size, size), flags)


@pytest.mark.parametrize("options", [("-threads", "2", "-thread_type", "slice"),
    ("-threads", "2", "-thread_type", "slice", "-flags2", "+fast"),
    ("-skip_loop_filter", "nointra"), ("-skip_loop_filter", "none")])
def test_multiple_slices(run_cli, tmp_path, options):
    stream = sps(width=2, height=2) + pps()
    for frame in (0, 1):
        for first in (0, 2):
            b = header(idr=frame == 0, frame=frame, poc=2*frame, first=first, deblock=0)
            pcm(b)
            pcm(b)
            stream += nal(5 if frame == 0 else 1, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(32, 32)*2, options)
