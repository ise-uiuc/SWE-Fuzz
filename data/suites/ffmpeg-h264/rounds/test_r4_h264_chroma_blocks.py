"""Chroma-only inter residuals and neighboring coded-block contexts. Round four."""
import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac, SCAN4


class DC422:
    """2x4 chroma DC uses repeated significance offsets and a capped level context."""
    def __init__(self, coder):
        self.c = coder
        self.index, self.pending, self.done = 0, None, False

    def bin(self, ctx, value):
        if ctx in range(97, 101) and self.index == 0 and self.pending is None:
            self.c.bin(ctx, value)
        elif self.pending is not None:
            self.c.bin(210+(0, 0, 1, 1, 2, 2, 2)[self.pending], value)
            self.pending = None
            self.done = bool(value)
        elif not self.done and self.index < 7:
            self.c.bin(149+(0, 0, 1, 1, 2, 2, 2)[self.index], value)
            if value:
                self.pending = self.index
            self.index += 1
        else:
            self.done = True
            self.c.bin(265 if ctx == 266 else ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self


@pytest.mark.parametrize("coding", ["cabac", "cavlc"])
@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (2, 8), (2, 10)])
@pytest.mark.parametrize("pattern", ["dc_last", "dc_dense", "ac_last", "ac_dense", "alternating"])
def test_chroma_residual_neighbor_contexts(run_cli, tmp_path, coding, chroma, depth, pattern):
    stream = sps(width=2, height=2, chroma=chroma, depth=depth, bypass=True, profile=244)+pps()
    b = header()
    for _ in range(4):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())+pps(cabac=coding == "cabac")
    b = header(kind=0, idr=False, frame=1, poc=2, cabac=coding == "cabac", qp_delta=-26-6*(depth-8))
    c = Cabac(0, qp=0)
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    size = 1 if depth == 8 else 2
    cbps, dc_flags = [], []
    nz = [[[0]*4 for _ in range(4*chroma)] for _ in range(2)]
    for mb in range(4):
        xmb, ymb = mb % 2, mb//2
        ac = pattern.startswith("ac") or pattern == "alternating"
        cbp = 2 if ac else 1
        if coding == "cabac":
            c.bin(11+int(xmb > 0)+int(ymb > 0), 0)
            c.bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
            a = cbps[mb-1] if xmb else 15
            top = cbps[mb-2] if ymb else 15
            for ctx in (int(not (a & 2))+2*int(not (top & 4)), 1+2*int(not (top & 8)),
                        int(not (a & 8))+2, 3):
                c.bin(73+ctx, 0)
            c.bin(77+int(xmb > 0)+2*int(ymb > 0), 1)
            c.bin(81+int(xmb > 0 and cbps[mb-1] >> 4 == 2)+2*int(ymb > 0 and cbps[mb-2] >> 4 == 2), ac)
            c.bin(60, 0)
        else:
            # Table 9-4: coded_block_pattern 16 and 32 map to 1 and 6.
            b.ue(0).ue(0).se(0).se(0).ue(6 if ac else 1).se(0)
        flags, plane_samples = [], [{}, {}]
        for plane in range(2):
            dc = ({4*chroma-1: -1} if pattern == "dc_last" else
                  {i: 17 if i % 2 else -2 for i in range(4*chroma)} if pattern == "dc_dense" else
                  {0: 1} if pattern == "alternating" and (mb+plane) % 2 else {})
            flags.append(bool(dc))
            if coding == "cabac":
                ctx = 97+int(xmb > 0 and dc_flags[mb-1][plane])+2*int(ymb > 0 and dc_flags[mb-2][plane])
                residual_cabac(DC422(c) if chroma == 2 else c, dc, cat=3, ctx=ctx, maxcoeff=4*chroma)
            else:
                cavlc(b, dc, maxcoeff=4*chroma)
            scan = (0, 1, 2, 3) if chroma == 1 else (0, 2, 1, 4, 6, 3, 5, 7)
            samples = plane_samples[plane]
            for pos, val in dc.items():
                block = scan[pos]
                samples[(block//2*4, block % 2*4)] = val
        for plane in range(2):
            samples = plane_samples[plane]
            if ac:
                for block in range(4*chroma):
                    bx, by = 2*xmb+block % 2, 2*chroma*ymb+block//2
                    vals = ({14: -1} if pattern == "ac_last" else
                            {i: 17 if i % 2 else -2 for i in range(15)} if pattern == "ac_dense" else
                            {0: 1} if (block+mb+plane) % 2 else {})
                    na = nz[plane][by][bx-1] if bx else None
                    nb = nz[plane][by-1][bx] if by else None
                    if coding == "cabac":
                        residual_cabac(c, vals, cat=4, ctx=101+int(bool(na))+2*int(bool(nb)), maxcoeff=15)
                    else:
                        nc = (na+nb+1)//2 if na is not None and nb is not None else na if na is not None else nb or 0
                        cavlc(b, vals, nc=nc, maxcoeff=15)
                    nz[plane][by][bx] = len(vals)
                    for pos, val in vals.items():
                        raster = SCAN4[pos+1]
                        samples[(block//2*4+raster//4, block % 2*4+raster % 4)] = val
            for (y, x), val in samples.items():
                off = (1024+plane*256*chroma+(ymb*8*chroma+y)*16+xmb*8+x)*size
                sample = (1 << (depth-1))+val
                expected[off:off+size] = bytes([sample]) if size == 1 else struct.pack("<H", sample)
        cbps.append(cbp << 4)
        dc_flags.append(flags)
        if coding == "cabac" and mb < 3:
            c.terminate(0)
    stream += nal(1, cabac_slice(b, c) if coding == "cabac" else b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32, chroma, depth)+bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""
