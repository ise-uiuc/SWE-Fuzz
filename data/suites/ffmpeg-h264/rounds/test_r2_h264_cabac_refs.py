"""CABAC reference-index unary codes and motion-vector overflow guards."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_cabac_motion import inter


SHAPES = [(0, i, 0) for i in range(4)] + [(1, i, 0) for i in (1, 2, 3, 4, 5, 8, 9, 20, 21)] + [(1, 22, i) for i in (1, 2, 3, 8, 12)]


class ReferenceBins:
    def __init__(self, coder, kind, mbtype, sub, ref):
        self.coder, self.ref = coder, ref
        if (kind == 0 and mbtype == 3) or (kind == 1 and mbtype == 22):
            ds = (0,) if kind == 0 else (0,) if sub in (1, 4, 5, 10) else (1,) if sub in (2, 6, 7, 11) else (0, 1)
            dirs, contexts = [ds]*4, [0, 1, 2, 3]
        elif kind == 0:
            dirs = [(0,)]*(1 if mbtype == 0 else 2)
            contexts = [0] if mbtype == 0 else [0, 1 if mbtype == 2 else 2]
        elif mbtype < 4:
            dirs, contexts = [((0,), (1,), (0, 1))[mbtype-1]], [0]
        else:
            pair = [(0, 0), (1, 1), (0, 1), (1, 0), (0, 2), (1, 2), (2, 0), (2, 1), (2, 2)][(mbtype-4)//2]
            dirs = [((0,), (1,), (0, 1))[i] for i in pair]
            contexts = [0, 1 if mbtype % 2 else 2]
        self.contexts = []
        for li in range(1 if kind == 0 else 2):
            for i, ds in enumerate(dirs):
                if li in ds:
                    self.contexts.append(contexts[i] if i == 0 or li in dirs[0] else 0)
        self.index = 0

    def bin(self, ctx, value):
        if ctx == 54:
            current = self.contexts[self.index] if self.ref else 0
            self.index += 1
            for _ in range(min(self.ref, 32)):
                self.coder.bin(54+current, 1)
                current = (current >> 2)+4
            if self.ref < 32:
                self.coder.bin(54+current, 0)
        else:
            self.coder.bin(ctx, value)
        return self

    def bypass(self, value):
        self.coder.bypass(value)
        return self


def reference_anchors():
    stream = sps(refs=4) + pps()
    stream += nal(5, pcm(header()).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    stream += nal(1, pcm(header(kind=0, idr=False, frame=2, poc=8), kind=0).bytes())
    return stream + pps(refs=3, cabac=True)


@pytest.mark.parametrize("kind,mbtype,sub", SHAPES)
@pytest.mark.parametrize("ref", [0, 1, 2, 3, 32])
def test_cabac_reference_unary_codes(run_cli, tmp_path, kind, mbtype, sub, ref):
    c = Cabac(kind)
    inter(ReferenceBins(c, kind, mbtype, sub, ref), kind, mbtype, sub, refs=3)
    b = header(kind=kind, idr=False, frame=3, poc=4, ref=0, cabac=True)
    stream = reference_anchors() + nal(1, cabac_slice(b, c), ref=0)
    # A fresh IDR also checks recovery after the invalid reference code.
    stream += pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*(5 if ref < 3 else 4),
               ("-err_detect", "explode"))
    if ref >= 3:
        assert f"Reference {ref if ref < 32 else -1} >= 3" in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("kind,mbtype,sub", SHAPES)
@pytest.mark.parametrize("axis", [0, 1])
def test_cabac_motion_vector_overflow(run_cli, tmp_path, kind, mbtype, sub, axis):
    c = Cabac(kind)
    mv = (1 << 26, 0) if axis == 0 else (0, 1 << 26)
    inter(c, kind, mbtype, sub, mv)
    b = header(kind=kind, idr=False, frame=3, poc=4, ref=0, cabac=True, override=1)
    stream = reference_anchors() + nal(1, cabac_slice(b, c), ref=0)
    stream += pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*4, ("-err_detect", "explode"))
    assert "overflow in decode_cabac_mb_mvd" in r.stderr
