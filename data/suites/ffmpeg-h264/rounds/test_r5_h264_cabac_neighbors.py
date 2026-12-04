"""CABAC skip/field contexts across several differently coded MBAFF pairs."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice


@pytest.mark.parametrize("layout", ["field", "checkerboard", "rows", "columns"])
@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 10), (3, 8)])
def test_mbaff_cabac_pcm_neighbor_field_contexts(run_cli, tmp_path, layout, chroma, depth):
    width, pairs_high = 3, 3
    stream = sps(width=width, height=pairs_high, frame_only=False, mbaff=True,
                 chroma=chroma, depth=depth)+pps()
    b = header(frame_only=False)
    for mb in range(18):
        if mb % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())+pps(cabac=True)
    b = header(kind=0, idr=False, frame=1, poc=2, frame_only=False, cabac=True)
    while len(b.s) % 8:
        b.u(1)
    payload = b.bytes(stop=False)
    raw = Bits()
    for _ in range((256, 384, 512, 768)[chroma]):
        raw.u(1 << (depth-1), depth)
    raw_pcm = raw.bytes(stop=False)
    flags = {}
    prev_flag = 0
    c = Cabac(0)

    def skip_ctx(x, y, field):
        top_y = y & ~1
        left = (x-1, top_y)
        if y % 2 and left in flags and field == flags[left]:
            left = (x-1, top_y+1)
        above = (x, top_y-1) if field else (x, y-1)
        if field and not y % 2 and flags.get(above):
            above = (x, top_y-2)
        return 11+int(left in flags)+int(above in flags)

    for row in range(pairs_high):
        if row:
            prev_flag = flags[(0, 2*row-1)]
        for x in range(width):
            y = 2*row
            field = (layout == "field" or
                     layout == "checkerboard" and (x+row) % 2 == 0 or
                     layout == "rows" and row % 2 == 0 or
                     layout == "columns" and x % 2 == 0)
            c.bin(skip_ctx(x, y, prev_flag), 0)
            ctx = int(bool(prev_flag) and x > 0)+int(bool(flags.get((x, y-2))))
            c.bin(70+ctx, field)
            for bottom in (0, 1):
                if bottom:
                    c.bin(skip_ctx(x, y+1, field), 0)
                # P slice's intra prefix, then I_PCM termination.
                c.bin(14, 1).bin(17, 1).terminate(1)
                payload += c.bytes()+raw_pcm
                states = c.states
                c = Cabac(0)
                c.states = states
                flags[(x, y+bottom)] = field
            last = row == pairs_high-1 and x == width-1
            c.terminate(last)
            prev_flag = field
    payload += c.bytes()+b"\x00\x00"
    stream += nal(1, payload)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96, chroma, depth)*2,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (2, 8), (2, 10)])
@pytest.mark.parametrize("mode", [1, 2, 3])
def test_cabac_nonzero_chroma_prediction_neighbors(run_cli, tmp_path, chroma, depth, mode):
    c = Cabac()
    modes = []
    for index in range(9):
        x, y = index % 3, index//3
        selected = mode if (x > 0 if mode == 1 else y > 0 if mode == 2 else x > 0 and y > 0) else 0
        c.bin(3, 0)
        for _ in range(16):
            c.bin(68, 1)
        ctx = int(x > 0 and modes[index-1] != 0)+int(y > 0 and modes[index-3] != 0)
        c.bin(64+ctx, selected != 0)
        if selected:
            c.bin(67, selected != 1)
            if selected != 1:
                c.bin(67, selected == 3)
        # The neighboring MBs all have CBP zero; unavailable MBs have
        # luma CBP 15 for purposes of the I-slice coding contexts.
        for cbp_ctx in (int(x > 0)+2*int(y > 0), 1+2*int(y > 0), int(x > 0)+2, 3):
            c.bin(73+cbp_ctx, 0)
        c.bin(77, 0)
        modes.append(selected)
        if index < 8:
            c.terminate(0)
    stream = sps(width=3, height=3, chroma=chroma, depth=depth)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma, depth), ("-err_detect", "explode"))
    assert r.stderr == ""
