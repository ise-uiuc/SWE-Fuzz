"""An 8x8 CBP does not imply that all three 4:4:4 planes have coefficients."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import residual_cabac
from test_r2_h264_dense_residual import Significance8
from test_r5_h264_reconstruction import put_sample


class EarlyLast8(Significance8):
    def bin(self, ctx, value):
        last = self.pending is not None and value
        super().bin(ctx, value)
        if last:
            self.index = 63
        return self


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("kind", [0, 2])
@pytest.mark.parametrize("active", [None, 0, 1, 2])
@pytest.mark.parametrize("bypass", [False, True])
def test_cabac_444_8x8_independent_coded_block_flags(run_cli, tmp_path, depth, kind, active, bypass):
    stream = sps(chroma=3, depth=depth, bypass=bypass, profile=244)+pps()
    stream += nal(5, pcm(header(), chroma=3, depth=depth).bytes())
    stream += pps(cabac=True, transform=True)
    b = header(kind=kind, idr=False, frame=1, poc=2, cabac=True,
               qp_delta=-26-6*(depth-8) if bypass else 0)
    c = Cabac(kind, qp=0 if bypass else 26)
    if kind == 0:
        c.bin(11, 0).bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
    else:
        c.bin(3, 0).bin(399, 1)
        for _ in range(4):
            c.bin(68, 1)
    # CBP=8: only the bottom-right 8x8 block is present.
    for ctx, value in ((73, 0), (74, 0), (75, 0), (76, 1)):
        c.bin(ctx, value)
    if kind == 0:
        c.bin(399, 1)
    c.bin(60, 0)
    for plane in range(3):
        # All neighboring blocks inside this MB have zero CBF.
        c.bin((1012, 1016, 1020)[plane], active == plane)
        if active == plane:
            values = {63: -1} if bypass else {0: 16}
            residual_cabac(EarlyLast8(c, (5, 9, 13)[plane]).start(), values,
                           cat=(5, 9, 13)[plane], cbf=False, maxcoeff=64)
    stream += nal(1, cabac_slice(b, c))
    expected = bytearray(flat_frame(chroma=3, depth=depth))
    if active is not None:
        if bypass:
            put_sample(expected, active*256+255, (1 << (depth-1))-1, depth)
        else:
            qmul = 26*16*(1 << (4+depth-8))
            delta = (((16*qmul+32) >> 6)+32) >> 6
            for y in range(8, 16):
                for x in range(8, 16):
                    put_sample(expected, active*256+y*16+x, (1 << (depth-1))+delta, depth)
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=3, depth=depth)+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""
