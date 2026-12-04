import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc


ORDER = [0, 1, 4, 5, 2, 3, 6, 7, 8, 9, 12, 13, 10, 11, 14, 15]


def modes(b, mode, large=False):
    cache = [[2]*4 for _ in range(4)]
    for i in range(0, 16, 4 if large else 1):
        x, y = ORDER[i] % 4, ORDER[i] // 4
        pred = min(cache[y][x-1] if x else 2, cache[y-1][x] if y else 2)
        b.u(mode == pred)
        if mode != pred:
            b.u(mode - (mode > pred), 3)
        for yy in range(y, y+(2 if large else 1)):
            for xx in range(x, x+(2 if large else 1)):
                cache[yy][xx] = mode


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("mode", range(9))
@pytest.mark.parametrize("block", [4, 8])
def test_intra_directions_and_border_exchange(run_cli, tmp_path, chroma, depth, mode, block):
    stream = sps(chroma=chroma, depth=depth, width=3, height=3, bypass=True, profile=244)
    stream += pps(transform=block == 8)
    b = header(qp_delta=-26-6*(depth-8), deblock=0)
    for index in range(9):
        if index != 4:
            pcm(b, chroma=chroma, depth=depth)
        else:
            b.ue(0)
            if block == 8:
                b.u(1)
            modes(b, mode, block == 8)
            if chroma != 3:
                b.ue(mode % 4)
            # All blocks have zero residual; DC/plane/directional predictions
            # from constant neighbors must reproduce exactly the same sample.
            b.ue(1 if chroma == 3 else 3)
    stream += nal(5, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma, depth),
           ("-err_detect", "explode", "-x264_build", "160" if mode % 2 else "1"))


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("intra_mode", [1, 2, 3, 4])
@pytest.mark.parametrize("deblock", [0, 2])
def test_intra16_chroma_prediction(run_cli, tmp_path, chroma, depth, intra_mode, deblock):
    stream = sps(chroma=chroma, depth=depth, width=3, height=3)
    stream += pps()
    b = header(deblock=deblock)
    for index in range(9):
        if index != 4:
            pcm(b, chroma=chroma, depth=depth)
        else:
            b.ue(intra_mode)
            if chroma != 3:
                b.ue(intra_mode-1)
            b.se(0)
            for _ in range(3 if chroma == 3 else 1):
                cavlc(b, {}, nc=16)
    stream += nal(5, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma, depth), ("-err_detect", "explode"))


@pytest.mark.parametrize("chroma", [1, 2, 3])
@pytest.mark.parametrize("mode", range(9))
def test_cabac_explicit_intra_modes(run_cli, tmp_path, chroma, mode):
    stream = sps(chroma=chroma, width=3, height=3) + pps(cabac=True)
    b = header(deblock=0)
    while len(b.s) % 8:
        b.u(1)
    payload = b.bytes(stop=False)
    c = Cabac()
    for index in range(9):
        xmb, ymb = index % 3, index // 3
        neighbors = int(xmb > 0 and index-1 != 4) + int(ymb > 0 and index-3 != 4)
        c.bin(3+neighbors, index != 4)
        if index != 4:
            # PCM resets the arithmetic engine but preserves probability states.
            c.terminate(1)
            payload += c.bytes() + bytes([128]) * (384, 512, 768)[chroma-1]
            states = c.states
            c = Cabac()
            c.states = states
            c.terminate(index == 8)
        else:
            cache = [[2]*4 for _ in range(4)]
            for raster in ORDER:
                x, y = raster % 4, raster // 4
                pred = min(cache[y][x-1] if x else 2, cache[y-1][x] if y else 2)
                c.bin(68, mode == pred)
                if mode != pred:
                    rem = mode-(mode > pred)
                    for shift in range(3):
                        c.bin(69, (rem >> shift) & 1)
                cache[y][x] = mode
            if chroma != 3:
                cmode = mode % 4
                c.bin(64, cmode != 0)
                if cmode:
                    c.bin(67, cmode != 1)
                    if cmode != 1:
                        c.bin(67, cmode != 2)
            for ctx in (73, 74, 75, 76):
                c.bin(ctx, 0)
            if chroma != 3:
                c.bin(80, 0)  # both PCM neighbors have chroma CBP 2
            c.terminate(0)
    payload += c.bytes() + b"\x00\x00"
    stream += nal(5, payload)
    decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma), ("-err_detect", "explode"))
