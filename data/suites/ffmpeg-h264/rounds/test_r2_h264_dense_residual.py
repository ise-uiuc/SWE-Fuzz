import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import residual_cabac, SCAN4
from test_r1_h264_intra_modes import ORDER


SIG8 = [0, 1, 2, 3, 4, 5, 5, 4, 4, 3, 3, 4, 4, 4, 5, 5,
        4, 4, 4, 4, 3, 3, 6, 7, 7, 7, 8, 9, 10, 9, 8, 7,
        7, 6, 11, 12, 13, 11, 6, 7, 8, 9, 14, 10, 9, 8, 6, 11,
        12, 13, 11, 6, 9, 14, 10, 9, 11, 12, 13, 11, 14, 10, 12]
ZIG8 = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
        12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
        35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
        58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63]
LAST8 = [0] + [1]*15 + [2]*16 + [3]*8 + [4]*8 + [5]*4 + [6]*4 + [7]*4 + [8]*3


class Significance8:
    def __init__(self, c, cat):
        self.c = c
        self.sig, self.last = {5: (402, 417), 9: (660, 690), 13: (718, 748)}[cat]

    def bin(self, ctx, value):
        # The older helper uses sequential offsets; 8x8 has its own maps.
        # Since those numerical ranges overlap, consume significance/last
        # events in syntax order rather than identify them by ctx alone.
        if self.pending is not None:
            i = self.pending
            self.pending = None
            self.c.bin(self.last + LAST8[i], value)
        elif self.index < 63:
            i = self.index
            self.index += 1
            self.c.bin(self.sig+SIG8[i], value)
            if value:
                self.pending = i
        else:
            self.c.bin(ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self

    def start(self):
        self.index, self.pending = 0, None
        return self


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("pattern", ["full_one", "full_large", "last", "sparse"])
def test_cabac_dense_8x8_inter_residual(run_cli, tmp_path, chroma, depth, pattern):
    values = ({i: 1 for i in range(64)} if pattern == "full_one" else
              {i: (17 if i % 2 else -2) for i in range(64)} if pattern == "full_large" else
              {63: -1} if pattern == "last" else {0: 16, 7: -17, 25: 1, 60: 2, 63: -1})
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps(transform=True)
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes()) + pps(cabac=True, transform=True)
    c = Cabac(0, qp=0)
    c.bin(11, 0).bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
    for ctx, value in ((73, 1), (73, 0), (73, 0), (76, 0)):
        c.bin(ctx, value)
    if chroma != 3:
        c.bin(77, 0)
    c.bin(399, 1).bin(60, 0)
    for plane in range(3 if chroma == 3 else 1):
        cat = (5, 9, 13)[plane]
        if chroma == 3:
            c.bin((1012, 1016, 1020)[plane], 1)
        residual_cabac(Significance8(c, cat).start(), values, cat=cat, cbf=False, maxcoeff=64)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=2, cabac=True,
                                       qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for plane in range(3 if chroma == 3 else 1):
        for position, coefficient in values.items():
            raster = ZIG8[position]
            off = (plane*256+(raster//8)*16+raster%8)*size
            value = (1 << (depth-1))+coefficient
            expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("level", [1, -1, 17, -31])
def test_cabac_full_4x4_inter_residual(run_cli, tmp_path, chroma, depth, level):
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps()
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes()) + pps(cabac=True)
    c = Cabac(0, qp=0)
    c.bin(11, 0).bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
    for ctx, value in ((73, 1), (73, 0), (73, 0), (76, 0)):
        c.bin(ctx, value)
    if chroma != 3:
        c.bin(77, 0)
    c.bin(60, 0)
    for plane in range(3 if chroma == 3 else 1):
        base = (93, 468, 480)[plane]
        residual_cabac(c, {i: level for i in range(16)}, cat=(2, 8, 12)[plane], ctx=base)
        c.bin(base+1, 0).bin(base+2, 0).bin(base, 0)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=2, cabac=True,
                                       qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for plane in range(3 if chroma == 3 else 1):
        for raster in SCAN4:
            off = (plane*256+(raster//4)*16+raster%4)*size
            value = (1 << (depth-1))+level
            expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("level", [1, -1, 17, -31])
def test_cabac_intra16_ac_without_dc(run_cli, tmp_path, chroma, depth, level):
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps(cabac=True)
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 1).bin(7, 0).bin(9, 1).bin(10, 0)
    if chroma != 3:
        c.bin(64, 0)
    c.bin(60, 0)
    for plane in range(3 if chroma == 3 else 1):
        c.bin((88, 463, 475)[plane], 0)
        cache = [[0]*4 for _ in range(4)]
        for i, raster in enumerate(ORDER):
            x, y = raster % 4, raster // 4
            ctx = int(cache[y][x-1] > 0) if x else 1
            ctx += 2*int(cache[y-1][x] > 0) if y else 2
            residual_cabac(c, {0: level} if i == 0 else {}, cat=(1, 7, 11)[plane],
                           ctx=(89, 464, 476)[plane]+ctx, maxcoeff=15)
            cache[y][x] = int(i == 0)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for plane in range(3 if chroma == 3 else 1):
        off = (plane*256+1)*size
        value = (1 << (depth-1))+level
        expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""
