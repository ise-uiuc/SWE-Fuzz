import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac
from test_r1_h264_intra_modes import modes, ORDER


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("mode", range(9))
@pytest.mark.parametrize("build", [1, 160])
def test_cabac_444_8x8_pcm_neighbor_compatibility(run_cli, tmp_path, depth, mode, build):
    b = header(deblock=0)
    while len(b.s) % 8:
        b.u(1)
    payload = b.bytes(stop=False)
    raw = Bits()
    for _ in range(768):
        raw.u(1 << (depth-1), depth)
    raw_pcm = raw.bytes(stop=False)
    c = Cabac()
    for index in range(9):
        xmb, ymb = index % 3, index // 3
        neighbors = int(xmb > 0 and index-1 != 4) + int(ymb > 0 and index-3 != 4)
        c.bin(3+neighbors, index != 4)
        if index != 4:
            c.terminate(1)
            payload += c.bytes() + raw_pcm
            states = c.states
            c = Cabac()
            c.states = states
            c.terminate(index == 8)
        else:
            c.bin(399, 1)
            cache = [[2]*4 for _ in range(4)]
            for i in (0, 4, 8, 12):
                x, y = ORDER[i] % 4, ORDER[i] // 4
                pred = min(cache[y][x-1] if x else 2, cache[y-1][x] if y else 2)
                c.bin(68, mode == pred)
                if mode != pred:
                    rem = mode-(mode > pred)
                    for shift in range(3):
                        c.bin(69, (rem >> shift) & 1)
                for yy in range(y, y+2):
                    for xx in range(x, x+2):
                        cache[yy][xx] = mode
            for ctx in (73, 74, 75, 76):
                c.bin(ctx, 0)
            c.terminate(0)
    payload += c.bytes() + b"\x00\x00"
    stream = sps(chroma=3, depth=depth, width=3, height=3) + pps(cabac=True, transform=True)
    stream += nal(5, payload)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48, 3, depth),
               ("-x264_build", str(build), "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("field", [False, True])
@pytest.mark.parametrize("target", [8, 9])
@pytest.mark.parametrize("mode", range(9))
@pytest.mark.parametrize("block", [4, 8])
def test_mbaff_intra_border_exchange(run_cli, tmp_path, chroma, depth, field, target, mode, block):
    stream = sps(width=3, height=3, frame_only=False, mbaff=True, chroma=chroma,
                 depth=depth, bypass=True, profile=244) + pps(transform=block == 8)
    b = header(frame_only=False, deblock=0, qp_delta=-26-6*(depth-8))
    for index in range(18):
        if index % 2 == 0:
            b.u(field)
        if index != target:
            pcm(b, chroma=chroma, depth=depth)
        else:
            b.ue(0)
            if block == 8:
                b.u(1)
            modes(b, mode, block == 8)
            if chroma != 3:
                b.ue(mode % 4)
            b.ue(1 if chroma == 3 else 3)
    stream += nal(5, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame(48, 96, chroma, depth),
           ("-x264_build", "1" if mode % 2 else "160", "-err_detect", "explode"))
