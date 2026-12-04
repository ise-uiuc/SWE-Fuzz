"""MBAFF skip runs span complete pairs and retain neighboring field flags."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps


@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 10), (3, 8), (3, 10)])
@pytest.mark.parametrize("pattern", ["all", "rows", "checkerboard", "columns"])
@pytest.mark.parametrize("field", [False, True])
def test_cavlc_skip_runs_across_mbaff_pairs(run_cli, tmp_path, chroma, depth, pattern, field):
    stream = sps(width=3, height=3, frame_only=False, mbaff=True,
                 chroma=chroma, depth=depth)+pps()
    b = header(frame_only=False)
    for pair in range(9):
        b.u(0)
        for _ in range(2):
            pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, frame_only=False)
    skipped = 0
    for pair in range(9):
        x, y = pair % 3, pair//3
        skip = (pattern == "all" or pattern == "rows" and y > 0 or
                pattern == "checkerboard" and (x+y) % 2 != 0 or
                pattern == "columns" and x == 1)
        if skip:
            skipped += 2
            continue
        b.ue(skipped).u(field)
        skipped = 0
        # The skip run is already consumed before this top macroblock.
        b.ue(30).align()
        for _ in range((256, 384, 512, 768)[chroma]):
            b.u(1 << (depth-1), depth)
        pcm(b, kind=0, chroma=chroma, depth=depth)
    if skipped:
        b.ue(skipped)
    stream += nal(1, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96, chroma, depth)*2,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
