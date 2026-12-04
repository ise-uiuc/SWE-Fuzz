"""Direct and explicit prediction share a macroblock and use different references. Round four."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps
from test_r2_h264_direct import direct_sps
from test_r3_h264_direct_refs import indexed_motion


def mixed_b8(b, subs, index, mv=(0, 0), field_flag=None):
    b.ue(0)
    if field_flag is not None:
        b.u(field_flag)
    b.ue(22)
    for sub in subs:
        b.ue(sub)
    dirs = [() if sub == 0 else (0,) if sub in (1, 4, 5, 10)
            else (1,) if sub in (2, 6, 7, 11) else (0, 1) for sub in subs]
    for li in range(2):
        for group, ds in enumerate(dirs):
            if li in ds:
                b.ue((index+group+li) % 3)
    for li in range(2):
        for sub, ds in zip(subs, dirs):
            if li in ds:
                for _ in range(1 if sub < 4 else 2 if sub < 10 else 4):
                    b.se(mv[0]).se(mv[1])
    b.ue(0)


@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("col_shape", [0, 1, 2, 3, "list1"])
@pytest.mark.parametrize("layout", ["progressive", "field_to_frame", "frame_to_field", "mixed"])
@pytest.mark.parametrize("build", [1, 160])
def test_mixed_direct_subpartitions_and_reference_indices(run_cli, tmp_path, spatial, col_shape, layout, build):
    aff = layout != "progressive"
    count = 18 if aff else 9
    stream = direct_sps(width=3, height=3, interlaced=aff, mbaff=aff,
                        inference=aff, refs=4)+pps(refs=3)
    for frame in range(3):
        b = header(idr=frame == 0, frame=frame, poc=2*frame, frame_only=not aff)
        for i in range(count):
            if aff and i % 2 == 0:
                b.u(0)
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    b = header(kind=int(col_shape == "list1"), idr=False, frame=3, poc=8, frame_only=not aff)
    for i in range(count):
        field = layout == "field_to_frame" or layout == "mixed" and i//2 % 2 == 0
        flag = field if aff and i % 2 == 0 else None
        if col_shape == "list1":
            mixed_b8(b, (2, 6, 7, 11), i % 3, (0, 0) if i % 3 else (1, -1), flag)
        else:
            temp = Bits()
            indexed_motion(temp, 0, col_shape, i % 3, (0, 0) if i % 3 else (1, -1))
            b.s += temp.s[:1]
            if flag is not None:
                b.u(flag)
            b.s += temp.s[1:]
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=4, poc=6, spatial=spatial, ref=0, frame_only=not aff)
    masks = ((0, 1, 2, 3), (0, 4, 6, 8), (10, 11, 12, 0), (0, 0, 3, 0))
    for i in range(count):
        field = layout == "frame_to_field" or layout == "mixed" and i//2 % 2 != 0
        mixed_b8(b, masks[i % 4], i % 3, (5, -7), field if aff and i % 2 == 0 else None)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96 if aff else 48)*5,
               ("-threads", "3", "-thread_type", "frame", "-x264_build", str(build), "-err_detect", "explode"))
    assert r.stderr == ""
