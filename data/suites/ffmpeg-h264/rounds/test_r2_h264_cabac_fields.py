import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_cabac_motion import inter


class PairBins:
    """Translate one-MB context indices for the bottom MB of an MBAFF pair."""
    def __init__(self, c, field, bottom=False, top_skipped=False, direct=False):
        self.c, self.field, self.bottom = c, field, bottom
        self.top_skipped, self.direct = top_skipped, direct
        self.first, self.cbp = True, 0

    def bin(self, ctx, value):
        if self.first:
            self.first = False
            if not (self.bottom and self.top_skipped):
                self.c.bin(ctx + int(self.bottom and not self.field and not self.top_skipped), value)
            if not self.bottom:
                self.c.bin(70, self.field)
        elif ctx == 27 and self.bottom and not self.field and not self.top_skipped and not self.direct:
            self.c.bin(28, value)
        elif ctx in (73, 74, 75, 76):
            newctx = (75, 76, 75, 76)[self.cbp] if self.bottom and not self.field else ctx
            self.cbp += 1
            self.c.bin(newctx, value)
        else:
            self.c.bin(ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self


def pair(c, kind, mbtype, sub, field, top_skip=False, bottom_skip=False):
    base = 24 if kind else 11
    if top_skip:
        c.bin(base, 1).bin(base, bottom_skip)
        if not bottom_skip:
            c.bin(70, field)
    else:
        inter(PairBins(c, field), kind, mbtype, sub, refs=2 if field else 1)
    if not bottom_skip:
        inter(PairBins(c, field, bottom=True, top_skipped=top_skip, direct=kind == 1 and mbtype == 0),
              kind, mbtype, sub, refs=2 if field else 1)
    elif not top_skip:
        c.bin(base+int(not field), 1)


@pytest.mark.parametrize("kind,mbtype,sub", [(0, i, 0) for i in range(4)] + [(0, 3, i) for i in (1, 2, 3)] +
                         [(1, i, 0) for i in (0, 1, 2, 3, 8, 9, 20, 21, 22)] + [(1, 22, i) for i in (1, 3, 8, 12)])
@pytest.mark.parametrize("field", [False, True])
@pytest.mark.parametrize("skips", [(False, False), (True, False), (False, True), (True, True)])
def test_cabac_mbaff_skip_and_partition_pairs(run_cli, tmp_path, kind, mbtype, sub, field, skips):
    stream = sps(frame_only=False, mbaff=True) + pps()
    b = header(frame_only=False).u(0)
    pcm(b)
    pcm(b)
    stream += nal(5, b.bytes()) + pps(cabac=True)
    c = Cabac(0)
    pair(c, 0, 0, 0, False, True, True)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=4, frame_only=False, cabac=True), c))
    c = Cabac(kind)
    pair(c, kind, mbtype, sub, field, *skips)
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2, ref=0,
                                      frame_only=False, cabac=True), c), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame(16, 32)*3,
           ("-threads", "2", "-thread_type", "frame", "-err_detect", "explode"))
