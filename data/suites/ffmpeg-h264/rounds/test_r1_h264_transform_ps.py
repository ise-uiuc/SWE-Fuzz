import struct

import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac


def scaling(count, variant):
    b = Bits()
    for index in range(count):
        present = variant != "missing" and (variant != "mixed" or index % 2 == 0)
        b.u(present)
        if not present:
            continue
        if variant == "default":
            b.se(-8)
        elif variant == "zero":
            b.se(0).se(-8)  # nextScale=0 after the first coefficient
        else:
            size = 16 if index < 6 else 64
            b.se(8+index)
            for _ in range(size-1):
                b.se(0)
    return b.s


@pytest.mark.parametrize("variant", ["missing", "default", "zero", "mixed", "different"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 3) for d in (8, 10, 12)])
def test_scaling_matrices(run_cli, tmp_path, variant, chroma, depth):
    count = 12 if chroma == 3 else 8
    stream = sps(chroma=chroma, depth=depth, scaling=scaling(count, variant))
    stream += pps(transform=True, scaling=scaling(count, variant), second_offset=3)
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth), ("-debug", "pict"))


def packed(value, count, depth):
    return (bytes([value]) if depth == 8 else struct.pack("<H", value)) * count


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("mode", ["i16", "i4", "i8"])
@pytest.mark.parametrize("depth,chroma", [(d, c) for d in (8, 10, 12) for c in (1, 2, 3)])
@pytest.mark.parametrize("level", [16, -16])
def test_integer_transform_dc(run_cli, tmp_path, coding, mode, depth, chroma, level):
    b = header()
    planes = 3 if chroma == 3 else 1
    if coding == "cavlc":
        if mode == "i16":
            b.ue(3)
        else:
            b.ue(0)
            if mode == "i8":
                b.u(1)
            b.s += "1" * (4 if mode == "i8" else 16)
        if chroma != 3:
            b.ue(0)
        if mode != "i16":
            b.ue(10 if chroma == 3 else 29)
        b.se(0)
        for _ in range(planes):
            cavlc(b, {0: level})
            if mode != "i16":
                for _ in range(3):
                    cavlc(b, {})
        payload = b.bytes()
    else:
        c = Cabac()
        c.bin(3, mode == "i16")
        if mode == "i16":
            c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
        else:
            if mode == "i8":
                c.bin(399, 1)
            for _ in range(4 if mode == "i8" else 16):
                c.bin(68, 1)
        if chroma != 3:
            c.bin(64, 0)
        if mode != "i16":
            for ctx, bit in [(73, 1), (73, 0), (73, 0), (76, 0)]:
                c.bin(ctx, bit)
            if chroma != 3:
                c.bin(77, 0)
        c.bin(60, 0)
        for plane in range(planes):
            if mode == "i16":
                residual_cabac(c, {0: level}, cat=(0, 6, 10)[plane], ctx=(88, 463, 475)[plane])
            elif mode == "i8":
                residual_cabac(c, {0: level}, cat=(5, 9, 13)[plane], cbf=chroma == 3,
                               ctx=(1015, 1019, 1023)[plane], maxcoeff=64)
            else:
                base = (93, 468, 480)[plane]
                residual_cabac(c, {0: level}, cat=(2, 8, 12)[plane], ctx=base+3)
                c.bin(base+3, 0).bin(base+3, 0).bin(base, 0)
        payload = cabac_slice(b, c)
    stream = sps(chroma=chroma, depth=depth) + pps(cabac=coding == "cabac", transform=mode == "i8")
    stream += nal(5, payload)
    qmul = (13 if mode != "i8" else 26) * 16 * (1 << ((4 if mode == "i8" else 6)+depth-8))
    dc = (level*qmul+128) >> 8 if mode == "i16" else (level*qmul+32) >> 6
    delta = (dc+32) >> 6
    midpoint = 1 << (depth-1)
    expected = packed(midpoint+delta, 256, depth)
    expected += packed(midpoint+delta if chroma == 3 else midpoint,
                       512 if chroma == 3 else 128*chroma, depth)
    decode(run_cli, tmp_path, stream, expected, ("-err_detect", "explode"))


@pytest.mark.parametrize("which", ["sps", "pps"])
def test_oversized_parameter_set(run_cli, tmp_path, which):
    bad = (sps() if which == "sps" else pps()) + b"\x55"*4200 + b"\x80"
    stream = sps() + bad + sps() + pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert ("Truncating likely oversized SPS" if which == "sps" else "Truncating likely oversized PPS") in r.stderr
