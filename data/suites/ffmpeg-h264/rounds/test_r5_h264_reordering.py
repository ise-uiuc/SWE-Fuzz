"""Reference list modifications, including field pic_num parity and duplicates."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps


@pytest.mark.parametrize("fields", [False, True])
@pytest.mark.parametrize("long_refs", [False, True])
@pytest.mark.parametrize("kind", [0, 1])
@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 1, 0)])
def test_reorder_multiple_existing_references(run_cli, tmp_path, fields, long_refs, kind, order):
    stream = sps(frame_only=not fields, refs=4)+pps(refs=3)
    for frame in range(3):
        # Frame anchors allow either field parity to select a long-term ref.
        for parity in (0, 1) if fields and not long_refs else (None,):
            idr = frame == 0 and parity in (None, 0)
            marking = Bits().ue(6).ue(frame).ue(0).s if long_refs and not idr else None
            b = header(idr=idr, frame=frame, poc=2*frame+(parity or 0),
                       frame_only=not fields, field=parity,
                       long_idr=long_refs, marking=marking)
            pcm(b)
            if fields and long_refs:
                pcm(b)
            stream += nal(5 if idr else 1, b.bytes())
    for parity in (0, 1) if fields else (None,):
        reorder = Bits()
        pred = 7 if fields else 3  # CurrPicNum = 2*frame_num+1 for a field.
        for frame in order:
            target = 2*frame+1 if fields else frame
            if long_refs:
                reorder.ue(2).ue(target)
            else:
                diff = (pred-target) % (32 if fields else 16)
                reorder.ue(0).ue((diff or (32 if fields else 16))-1)
                pred = target
        reorder.ue(3)
        b = header(kind=kind, idr=False, frame=3, poc=6+(parity or 0),
                   frame_only=not fields, field=parity, ref=0, reorder=reorder.s)
        b.ue(1)
        stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32 if fields else 16)*4,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
