"""CABAC B macroblock contexts with coded left and top neighbors."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_cabac_motion import inter
from test_r1_h264_residual import residual_cabac
from test_r5_h264_reconstruction import put_sample


class GridContexts:
    def __init__(self, coder, x, y, direct):
        self.c, self.x, self.y, self.direct = coder, x, y, direct
        self.cbp = 0

    def bin(self, ctx, value):
        if ctx == 24:
            ctx += int(self.x > 0) + int(self.y > 0)
        elif ctx == 27:
            ctx += (int(self.x > 0) + int(self.y > 0)) * (not self.direct)
        elif ctx in (73, 74, 75, 76):
            ctx = 73 + (int(self.x > 0)+2*int(self.y > 0),
                        1+2*int(self.y > 0), int(self.x > 0)+2, 3)[self.cbp]
            self.cbp += 1
        self.c.bin(ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self


@pytest.mark.parametrize("shape,sub", [(i, 0) for i in range(23)] + [(22, i) for i in range(1, 13)])
def test_b_cabac_partition_shapes_with_coded_neighbors(run_cli, tmp_path, shape, sub):
    stream = sps(width=3, height=3) + pps(transform=True)
    b = header()
    for _ in range(9):
        pcm(b)
    stream += nal(5, b.bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=8).ue(9).bytes())
    stream += pps(cabac=True, transform=True)
    c = Cabac(1)
    direct = shape == 0
    for mb in range(9):
        inter(GridContexts(c, mb % 3, mb // 3, direct), 1, shape, sub)
        if mb < 8:
            c.terminate(0)
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0, cabac=True)
    stream += nal(1, cabac_slice(b, c), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48)*3,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
def test_intra16_dc_cbf_with_zero_dc_neighbors(run_cli, tmp_path, chroma, depth):
    c = Cabac(qp=0)
    for mb in range(4):
        x, y = mb % 2, mb // 2
        c.bin(3+int(x > 0)+int(y > 0), 1)
        c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
        if chroma != 3:
            c.bin(64, 0)
        c.bin(60, 0)
        for plane in range(3 if chroma == 3 else 1):
            residual_cabac(c, {0: 1} if mb == 3 else {},
                           cat=(0, 6, 10)[plane],
                           ctx=(85, 460, 472)[plane]+int(x == 0)+2*int(y == 0))
        if mb < 3:
            c.terminate(0)
    stream = sps(width=2, height=2, chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=True) + nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    for plane in range(3 if chroma == 3 else 1):
        put_sample(expected, plane*1024+16*32+16, (1 << (depth-1))+1, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("build", [1, 160])
@pytest.mark.parametrize("layout", ["all8", "checkerboard", "rows"])
def test_444_cabac_mixed_transform_size_neighbors(run_cli, tmp_path, depth, build, layout):
    c = Cabac()
    sizes = []
    for mb in range(9):
        x, y = mb % 3, mb // 3
        large = (layout == "all8" or layout == "checkerboard" and (x+y) % 2 == 0
                 or layout == "rows" and y % 2 == 0)
        ctx = int(x > 0 and sizes[mb-1]) + int(y > 0 and sizes[mb-3])
        c.bin(3, 0).bin(399+ctx, large)
        sizes.append(large)
        for _ in range(4 if large else 16):
            c.bin(68, 1)
        for ctx in (int(x > 0)+2*int(y > 0), 1+2*int(y > 0), int(x > 0)+2, 3):
            c.bin(73+ctx, 0)
        if mb < 8:
            c.terminate(0)
    stream = sps(width=3, height=3, chroma=3, depth=depth) + pps(cabac=True, transform=True)
    stream += nal(5, cabac_slice(header(deblock=0), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48, 3, depth),
               ("-x264_build", str(build), "-err_detect", "explode"))
    assert r.stderr == ""
