import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice, i_flat


def mvd(c, base, value, amvd=0):
    v = abs(value)
    c.bin(base + (amvd > 2) + (amvd > 32), v != 0)
    if not v:
        return
    ctx = base+3
    for count in range(1, min(v, 9)):
        c.bin(ctx, 1)
        if count < 4:
            ctx += 1
    if v < 9:
        c.bin(ctx, 0)
    else:
        rest, k = v-9, 3
        while rest >= 1 << k:
            c.bypass(1)
            rest -= 1 << k
            k += 1
        c.bypass(0)
        for bit in format(rest, f"0{k}b"):
            c.bypass(int(bit))
    c.bypass(value < 0)


def bsub(c, sub):
    c.bin(36, sub != 0)
    if sub == 0:
        return
    c.bin(37, sub > 2)
    if sub <= 2:
        c.bin(39, sub-1)
        return
    c.bin(38, sub >= 7)
    if sub >= 7:
        c.bin(39, sub >= 11)
        if sub >= 11:
            c.bin(39, sub-11)
            return
    val = sub - (7 if sub >= 7 else 3)
    c.bin(39, val >> 1).bin(39, val & 1)


def inter(c, kind, mb_type, sub=0, mv=(0, 0), refs=1):
    c.bin(11 if kind == 0 else 24, 0)
    if kind == 0:
        c.bin(14, 0).bin(15, mb_type in (1, 2))
        if mb_type in (1, 2):
            c.bin(17, 2-mb_type)
        else:
            c.bin(16, mb_type == 3)
    else:
        c.bin(27, mb_type != 0)
        if mb_type:
            c.bin(30, mb_type > 2)
            if mb_type <= 2:
                c.bin(32, mb_type-1)
            else:
                val = mb_type-3 if mb_type < 11 else 14 if mb_type == 11 else 15 if mb_type == 22 else (mb_type+4)//2
                for ctx, bit in zip((31, 32, 32, 32), format(val, "04b")):
                    c.bin(ctx, int(bit))
                if 12 <= mb_type <= 21:
                    c.bin(32, (mb_type+4) % 2)
    dirs = [(), (0,), (1,), (0, 1)]
    subpartition = (kind == 0 and mb_type == 3) or (kind == 1 and mb_type == 22)
    if subpartition:
        for _ in range(4):
            if kind == 1:
                bsub(c, sub)
            else:
                c.bin(21, sub == 0)
                if sub:
                    c.bin(22, sub != 1)
                    if sub != 1:
                        c.bin(23, sub == 2)
        ds = (0,) if kind == 0 else dirs[0 if sub == 0 else 1 if sub in (1, 4, 5, 10) else 2 if sub in (2, 6, 7, 11) else 3]
        shape = sub if kind == 0 else (0 if sub < 4 else 1 if sub in (4, 6, 8) else 2 if sub < 10 else 3)
        small = [[(0, 0, 2, 2)], [(0, 0, 2, 1), (0, 1, 2, 1)],
                 [(0, 0, 1, 2), (1, 0, 1, 2)], [(0, 0, 1, 1), (1, 0, 1, 1), (0, 1, 1, 1), (1, 1, 1, 1)]][shape]
        groups = [[(x+2*(i%2), y+2*(i//2), w, h, ds) for x, y, w, h in small] for i in range(4)]
    else:
        if kind == 0:
            directions = [(0,)] * (1 if mb_type == 0 else 2)
            vertical = mb_type == 2
        elif mb_type < 4:
            directions = [dirs[mb_type]]
            vertical = False
        else:
            pairs = [(1, 1), (2, 2), (1, 2), (2, 1), (1, 3), (2, 3), (3, 1), (3, 2), (3, 3)]
            a, b = pairs[(mb_type-4)//2]
            directions = [dirs[a], dirs[b]]
            vertical = mb_type % 2 == 1
        groups = [[(0, 0, 4, 4, directions[0])]] if len(directions) == 1 else [
            [(2*i if vertical else 0, 0 if vertical else 2*i, 2 if vertical else 4,
              4 if vertical else 2, ds)] for i, ds in enumerate(directions)]
    for li in range(1 if kind == 0 else 2):
        if refs > 1:
            for group in groups:
                if li in group[0][4]:
                    c.bin(54, 0)
    for li in range(1 if kind == 0 else 2):
        cache = [[[0, 0] for _ in range(4)] for _ in range(4)]
        for group in groups:
            for x, y, w, h, ds in group:
                if li not in ds:
                    continue
                for axis, base in enumerate((40, 47)):
                    a = cache[y][x-1][axis] if x else 0
                    b = cache[y-1][x][axis] if y else 0
                    mvd(c, base, mv[axis], a+b)
                for yy in range(y, y+h):
                    for xx in range(x, x+w):
                        cache[yy][xx] = [min(abs(v), 70) for v in mv]
    for ctx in (73, 74, 75, 76):
        c.bin(ctx, 0)
    c.bin(77, 0)


@pytest.mark.parametrize("kind,mb_type,sub", [(0, i, 0) for i in range(4)] + [(0, 3, i) for i in range(1, 4)] +
    [(1, i, 0) for i in range(23)] + [(1, 22, i) for i in range(1, 13)])
@pytest.mark.parametrize("mv", [(0, 0), (1, -3), (9, -35), (80, -140)])
def test_cabac_motion_and_subdivisions(run_cli, tmp_path, kind, mb_type, sub, mv):
    stream = sps() + pps(cabac=True)
    c = Cabac()
    i_flat(c, "i4")
    stream += nal(5, cabac_slice(header(), c))
    c = Cabac(0)
    c.bin(11, 1)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=4, cabac=True), c))
    c = Cabac(kind)
    inter(c, kind, mb_type, sub, mv)
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2, ref=0, cabac=True), c), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame()*3, ("-threads", "2", "-err_detect", "explode"))


@pytest.mark.parametrize("depth,chroma", [(d, c) for d in (8, 10, 12) for c in (0, 1, 2, 3)])
def test_cabac_pcm(run_cli, tmp_path, depth, chroma):
    b = header()
    while len(b.s) % 8:
        b.u(1)
    c = Cabac()
    c.bin(3, 1).terminate(1)
    raw = Bits()
    for _ in range((256, 384, 512, 768)[chroma]):
        raw.u(1 << (depth-1), depth)
    restart = Cabac().terminate(1).bytes()
    stream = sps(chroma=chroma, depth=depth) + pps(cabac=True)
    stream += nal(5, b.bytes(stop=False) + c.bytes() + raw.bytes(stop=False) + restart + b"\x00\x00")
    decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth), ("-err_detect", "explode"))
