"""Spatial direct neighbors with positive reference indices in CABAC B slices."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_cabac_motion import inter


class DirectNeighbors:
    def __init__(self, coder, mb, direct, direct_shape):
        self.c, self.x, self.y = coder, mb % 3, mb // 3
        self.direct, self.cbp = direct, 0
        self.direct_shape = direct_shape

    def bin(self, ctx, value):
        if ctx == 24:
            ctx += int(self.x > 0)+int(self.y > 0)
        elif ctx == 27:
            # Checkerboard neighbors have the opposite direct status.
            ctx += (int(self.x > 0)+int(self.y > 0))*(self.direct or self.direct_shape == 22)
        elif ctx == 54:
            # The neighbor's ref_idx is 1, but direct neighbors are excluded
            # from the reference-index context (H.264 9.3.3.1.1.7).
            ctx += (int(self.x > 0)+2*int(self.y > 0))*self.direct
            self.c.bin(ctx, 1).bin(58, 0)
            return self
        elif ctx in (73, 74, 75, 76):
            ctx = 73 + (int(self.x > 0)+2*int(self.y > 0),
                        1+2*int(self.y > 0), int(self.x > 0)+2, 3)[self.cbp]
            self.cbp += 1
        self.c.bin(ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("direct_shape", [0, 22])
@pytest.mark.parametrize("threads", [1, 3])
def test_cabac_direct_neighbors_do_not_count_positive_refs(run_cli, tmp_path, depth, direct_shape, threads):
    stream = sps(width=3, height=3, depth=depth, refs=4)+pps()
    for frame in range(2):
        b = header(idr=frame == 0, frame=frame, poc=2*frame)
        for _ in range(9):
            pcm(b, depth=depth)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    stream += nal(1, header(kind=0, idr=False, frame=2, poc=8).ue(9).bytes())
    stream += pps(cabac=True, refs=2)
    c = Cabac(1)
    for mb in range(9):
        direct = mb % 2 == 1
        proxy = DirectNeighbors(c, mb, direct, direct_shape)
        inter(proxy, 1, direct_shape if direct else 3, refs=2)
        if mb < 8:
            c.terminate(0)
    b = header(kind=1, idr=False, frame=3, poc=4, ref=0, cabac=True, spatial=True)
    stream += nal(1, cabac_slice(b, c), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48, depth=depth)*4,
               ("-threads", str(threads), "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
