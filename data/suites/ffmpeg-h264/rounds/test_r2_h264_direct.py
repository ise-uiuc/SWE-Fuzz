"""Direct prediction with moving neighbors and mixed frame/field references."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps
from test_r1_h264_motion import inter_mb


def direct_sps(*, width=3, height=3, interlaced=False, mbaff=False,
               inference=True, chroma=1, depth=8, refs=4):
    b = Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(chroma)
    if chroma == 3:
        b.u(0)
    b.ue(depth-8).ue(depth-8).u(0).u(0)
    b.ue(0).ue(0).ue(0).ue(refs).u(1).ue(width-1).ue(height-1)
    b.u(not interlaced)
    if interlaced:
        b.u(mbaff)
    b.u(inference).u(0).u(0)
    return nal(7, b.bytes())


def motion(b, kind, mbtype, sub=0, mv=(0, 0), refs=1, field_flag=None):
    temp = Bits()
    # The older helper omits ref_idx for type 4 (P_8x8ref0). B type 4
    # is B_L0_L0_16x8 and must carry those indices. Its payload is the
    # same as B_L1_L1_16x8, with the list numbers exchanged.
    substitute = kind == 1 and mbtype == 4 and refs > 1
    inter_mb(temp, kind, 6 if substitute else mbtype, sub, mv, references=refs)
    if substitute:
        temp.s = temp.s[:1] + Bits().ue(4).s + temp.s[6:]
    # mb_field_decoding_flag follows mb_skip_run for the top MB of a pair.
    b.s += temp.s[:1]
    if field_flag is not None:
        b.u(field_flag)
    b.s += temp.s[1:]


def flag_for(mode, pair):
    return mode == "field" or (mode == "mixed" and pair % 2 == 0)


def direct_stream(coltype, spatial, inference=True, colmode=None, curmode=None,
                  colmv=(0, 0), chroma=1, depth=8, neighbor=3):
    aff = colmode is not None
    width, height = 3, 3
    count = width*height*(2 if aff else 1)
    stream = direct_sps(width=width, height=height, interlaced=aff, mbaff=aff,
                        inference=inference, chroma=chroma, depth=depth) + pps()
    b = header(frame_only=not aff)
    for index in range(count):
        if aff and index % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    is_b = coltype.startswith("b")
    if is_b:
        b = header(kind=0, idr=False, frame=1, poc=8, frame_only=not aff)
        for index in range(count):
            motion(b, 0, 0, field_flag=0 if aff and index % 2 == 0 else None)
        stream += nal(1, b.bytes())
    b = header(kind=1 if is_b else 0, idr=False, frame=2 if is_b else 1,
               poc=6, frame_only=not aff)
    for index in range(count):
        field = flag_for(colmode, index//2) if aff else False
        field_flag = field if aff and index % 2 == 0 else None
        if coltype == "intra":
            if field_flag is not None:
                b.ue(0).u(field_flag).ue(30).align()
                for _ in range((256, 384, 512, 768)[chroma]):
                    b.u(1 << (depth-1), depth)
            else:
                pcm(b, kind=0, chroma=chroma, depth=depth)
        else:
            mbtype = {"p16": 0, "p16x8": 1, "p8x16": 2, "p8": 3,
                      "b_l1": 2, "b8_l1": 22}[coltype]
            motion(b, int(is_b), mbtype, sub=2 if coltype == "b8_l1" else 3 if coltype == "p8" else 0,
                   mv=colmv, refs=2 if field else 1, field_flag=field_flag)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=3 if is_b else 2, poc=2,
               spatial=spatial, ref=0, frame_only=not aff)
    for index in range(count):
        field = flag_for(curmode, index//2) if aff else False
        field_flag = field if aff and index % 2 == 0 else None
        # Moving L0, L1 or bidirectional neighbors bypass the all-zero shortcut.
        if (index//2 if aff else index) % 3 == 0:
            motion(b, 1, neighbor, mv=(5, -7), refs=2 if field else 1, field_flag=field_flag)
        else:
            motion(b, 1, 22 if index % 2 else 0, sub=0, field_flag=field_flag)
    stream += nal(1, b.bytes(), ref=0)
    return stream, count, 4 if is_b else 3


@pytest.mark.parametrize("coltype", ["p16", "p16x8", "p8x16", "p8", "intra", "b_l1", "b8_l1"])
@pytest.mark.parametrize("spatial,inference", [(s, i) for s in (False, True) for i in (False, True)])
@pytest.mark.parametrize("colmv,neighbor", [((0, 0), 1), ((1, -1), 2), ((7, -9), 3)])
def test_direct_with_moving_neighbors(run_cli, tmp_path, coltype, spatial, inference, colmv, neighbor):
    stream, _, frames = direct_stream(coltype, spatial, inference, colmv=colmv, neighbor=neighbor)
    decode(run_cli, tmp_path, stream, flat_frame(48, 48)*frames,
           ("-threads", "2", "-thread_type", "frame", "-err_detect", "explode"))


@pytest.mark.parametrize("colmode,curmode", [(a, b) for a in ("frame", "field", "mixed")
                                            for b in ("frame", "field", "mixed")])
@pytest.mark.parametrize("coltype", ["p16", "p8", "intra", "b_l1"])
@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("colmv", [(0, 0), (7, -9)])
def test_mbaff_direct_converts_colocated_motion(run_cli, tmp_path, colmode, curmode, coltype, spatial, colmv):
    stream, _, frames = direct_stream(coltype, spatial, colmode=colmode, curmode=curmode, colmv=colmv)
    decode(run_cli, tmp_path, stream, flat_frame(48, 96)*frames,
           ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
