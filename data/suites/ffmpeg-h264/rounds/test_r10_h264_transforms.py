"""Exact samples for field inverse transforms and CABAC neighbor transitions."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_cabac_motion import inter
from test_r5_h264_reconstruction import put_sample


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (2, 8), (2, 10), (3, 8), (3, 10)])
@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("qp", [0, 26])
def test_inter_field_dc_inverse_transform(run_cli, tmp_path, chroma, depth, large, qp):
    stream = sps(chroma=chroma, depth=depth, frame_only=False, width=2, height=2)
    stream += pps(transform=large)
    b = header(frame_only=False)
    for _ in range(8):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    for parity in (0, 1):
        b = header(kind=0, idr=False, frame=1, poc=2+parity,
                   frame_only=False, field=parity, qp_delta=qp-26)
        for mb in range(4):
            b.ue(0).ue(0).se(0).se(0)
            if mb != 3:
                b.ue(0)
                continue
            b.ue(4 if chroma == 3 else 5)  # Inter CBP=8.
            if large:
                b.u(1)
            b.se(0)
            for _ in range(3 if chroma == 3 else 1):
                # One DC coefficient in the bottom-right 4x4/8x8 block.
                for sub in range(4):
                    cavlc(b, {0: 16} if sub == (0 if large else 3) else {})
        stream += nal(1, b.bytes())
    expected = bytearray(flat_frame(32, 64, chroma, depth))
    block = 8 if large else 4
    # Flat scaling lists, H.264 inverse quantization at QP 0 or 26.
    dequant = (10 if qp == 0 else 208) * (1 << (depth-8))
    delta = (16 * dequant // (2 if large else 1) + 32) >> 6
    for plane in range(3 if chroma == 3 else 1):
        for y in range(64-2*block, 64):
            for x in range(32-block, 32):
                put_sample(expected, plane*2048+y*32+x, (1 << (depth-1))+delta, depth)
    r = decode(run_cli, tmp_path, stream,
               flat_frame(32, 64, chroma, depth)+bytes(expected),
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""


class InterGrid:
    def __init__(self, c, mb, coded):
        self.c, self.x, self.y = c, mb % 2, mb // 2
        self.coded, self.group = coded, 0

    def bin(self, ctx, value):
        if ctx == 77:
            return self  # 4:4:4 has no separate chroma coded-block pattern.
        if ctx == 11:
            ctx += int(self.x > 0)+int(self.y > 0)
        elif ctx in (73, 74, 75, 76):
            ctx = 73 + ((int(self.x > 0)+2*int(self.y > 0),
                         (0 if self.coded else 1)+2*int(self.y > 0),
                         int(self.x > 0)+(0 if self.coded else 2),
                         0 if self.coded else 3)[self.group])
            self.group += 1
            value = self.coded
        self.c.bin(ctx, value)
        return self

    def bypass(self, value):
        self.c.bypass(value)
        return self


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("build", [1, 160])
def test_cabac_444_inter8_with_inter4_neighbors(run_cli, tmp_path, depth, build):
    stream = sps(chroma=3, depth=depth, width=2, height=2)+pps()
    b = header()
    for _ in range(4):
        pcm(b, chroma=3, depth=depth)
    stream += nal(5, b.bytes())+pps(cabac=True, transform=True)
    c = Cabac(0)
    for mb in range(4):
        proxy = InterGrid(c, mb, mb == 3)
        inter(proxy, 0, 0)
        if mb == 3:
            c.bin(399, 1).bin(60, 0)
            for base in (1012, 1016, 1020):
                for _ in range(4):
                    c.bin(base, 0)  # Empty coded 8x8 blocks in every plane.
        if mb < 3:
            c.terminate(0)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=2, cabac=True), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32, 3, depth)*2,
               ("-x264_build", str(build), "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("changes", [(1, 1, 0, -1), (-1, -1, 0, 1)])
def test_cabac_quantizer_difference_context_changes(run_cli, tmp_path, depth, changes):
    c = Cabac()
    previous = 0
    for mb, delta in enumerate(changes):
        x, y = mb % 2, mb // 2
        c.bin(3+int(x > 0)+int(y > 0), 1)
        c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0).bin(64, 0)
        c.bin(60+int(previous != 0), delta != 0)
        if delta:
            value = 2*abs(delta)-int(delta > 0)
            for i in range(1, value):
                c.bin(62 if i == 1 else 63, 1)
            c.bin(62 if value == 1 else 63, 0)
        c.bin(85+int(x == 0)+2*int(y == 0), 0)
        previous = delta
        if mb < 3:
            c.terminate(0)
    stream = sps(width=2, height=2, depth=depth)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32, depth=depth),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("coeffs", ["ac", "both"])
def test_intra_field_ac_inverse_transform(run_cli, tmp_path, chroma, depth, large, coeffs):
    stream = sps(chroma=chroma, depth=depth, frame_only=False, width=2, height=2)
    stream += pps(transform=large)
    for parity in (0, 1):
        b = header(frame_only=False, field=parity, poc=parity)
        for _ in range(3):
            pcm(b, chroma=chroma, depth=depth)
        b.ue(0)
        if large:
            b.u(1)
        b.s += "1"*(4 if large else 16)
        if chroma != 3:
            b.ue(0)
        b.ue(13 if chroma == 3 else 32).se(0)  # Intra CBP=8.
        for _ in range(3 if chroma == 3 else 1):
            if large:
                cavlc(b, {0: 16} if coeffs == "both" else {})
                cavlc(b, {0: 1})
                cavlc(b, {})
                cavlc(b, {})
            else:
                for _ in range(3):
                    cavlc(b, {})
                cavlc(b, {0: 16, 1: 1} if coeffs == "both" else {1: 1})
        stream += nal(5, b.bytes())
    expected = bytearray(flat_frame(32, 64, chroma, depth))
    block = 8 if large else 4
    scale = 1 << (depth-8)
    dc = (1664 if large else 3328)*scale if coeffs == "both" else 0
    # The first AC position of each field scan is vertical, so the same
    # inverse-transform basis used for frame scans acts along field rows.
    ac = [144, 120, 72, 36, -36, -72, -120, -144] if large else [256, 128, -128, -256]
    for plane in range(3 if chroma == 3 else 1):
        for y in range(64-2*block, 64):
            delta = (dc+ac[(y-(64-2*block))//2]*scale+32) >> 6
            for x in range(32-block, 32):
                put_sample(expected, plane*2048+y*32+x, (1 << (depth-1))+delta, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""
