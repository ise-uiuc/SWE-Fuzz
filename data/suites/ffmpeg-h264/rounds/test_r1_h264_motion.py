import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps


def inter_mb(b, kind, mb_type, sub=0, mv=(0, 0), references=1):
    b.ue(0).ue(mb_type)  # mb_skip_run, mb_type
    if kind == 0:
        directions = [(0,)] * (1 if mb_type == 0 else 2)
        if mb_type in (3, 4):
            directions = [(0,)] * 4
    else:
        if mb_type == 0:
            b.ue(0)
            return
        dirs = [(), (0,), (1,), (0, 1)]
        if mb_type < 4:
            directions = [dirs[mb_type]]
        elif mb_type == 22:
            directions = [dirs[0 if sub == 0 else 1 if sub in (1, 4, 5, 10) else 2 if sub in (2, 6, 7, 11) else 3]] * 4
        else:
            pairs = [(1, 1), (2, 2), (1, 2), (2, 1), (1, 3), (2, 3), (3, 1), (3, 2), (3, 3)]
            a, c = pairs[(mb_type - 4) // 2]
            directions = [dirs[a], dirs[c]]
    subpartition = (kind == 0 and mb_type in (3, 4)) or (kind == 1 and mb_type == 22)
    if subpartition:
        for _ in range(4):
            b.ue(sub)
    # Reference indices precede all motion differences, grouped by list.
    for li in range(1 if kind == 0 else 2):
        for ds in directions:
            if li in ds and references > 1 and mb_type != 4:
                if references == 2:
                    b.u(1)  # te(v)=0
                else:
                    b.ue(0)
    for li in range(1 if kind == 0 else 2):
        for ds in directions:
            if li in ds:
                count = (1, 2, 2, 4)[sub] if kind == 0 and subpartition else (1 if sub < 4 else 2 if sub < 10 else 4) if subpartition else 1
                for _ in range(count):
                    b.se(mv[0]).se(mv[1])
    b.ue(0)  # inter coded_block_pattern=0


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in range(4) for d in (8, 10, 12)])
@pytest.mark.parametrize("mv", [(0, 0), (1, -3), (32, -32)])
def test_inter_partitions_and_edge_emulation(run_cli, tmp_path, chroma, depth, mv):
    stream = sps(chroma=chroma, depth=depth, width=2, height=2) + pps()
    b = header(deblock=0)
    for _ in range(4):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    frame = 1
    for mb_type, sub in [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (3, 2), (3, 3), (4, 0)]:
        b = header(kind=0, idr=False, frame=frame, poc=2 * frame, deblock=0)
        for _ in range(4):
            inter_mb(b, 0, mb_type, sub, mv)
        stream += nal(1, b.bytes())
        frame += 1
    decode(run_cli, tmp_path, stream, flat_frame(32, 32, chroma, depth) * 9,
           ("-threads", "2", "-thread_type", "frame", "-err_detect", "explode"))


@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("mb_type,sub", [(i, 0) for i in range(23)] + [(22, i) for i in range(1, 13)])
def test_b_prediction_partitions(run_cli, tmp_path, spatial, mb_type, sub):
    stream = sps(width=2, height=2) + pps(bipred=2)
    b = header()
    for _ in range(4):
        pcm(b)
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=4)
    for _ in range(4):
        inter_mb(b, 0, 0)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, spatial=spatial, ref=0)
    for _ in range(4):
        inter_mb(b, 1, mb_type, sub, (1, -1))
    stream += nal(1, b.bytes(), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame(32, 32) * 3,
           ("-threads", "2", "-thread_type", "frame", "-err_detect", "explode"))


@pytest.mark.parametrize("references", [2, 3])
@pytest.mark.parametrize("mb_type", [0, 1, 2, 3])
def test_multiple_reference_indices(run_cli, tmp_path, references, mb_type):
    stream = sps(refs=references) + pps(refs=references)
    stream += nal(5, pcm(header()).bytes())
    for frame in range(1, references):
        stream += nal(1, pcm(header(kind=0, idr=False, frame=frame, poc=2*frame), kind=0).bytes())
    b = header(kind=0, idr=False, frame=references, poc=2*references)
    inter_mb(b, 0, mb_type, references=references)
    stream += nal(1, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame() * (references + 1))
