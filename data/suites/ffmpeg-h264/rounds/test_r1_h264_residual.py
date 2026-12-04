"""Residual samples with QP zero and transform bypass have exact spatial values."""
import struct
import pytest
from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice


SCAN4 = [0, 1, 4, 8, 5, 2, 3, 6, 9, 12, 13, 10, 7, 11, 14, 15]


def cavlc(b, values, nc=0, maxcoeff=16):
    positions = sorted(values, reverse=True)
    levels = [values[p] for p in positions]
    trailing = 0
    for v in levels[:3]:
        if abs(v) != 1:
            break
        trailing += 1
    total = len(levels)
    if maxcoeff == 4:
        lengths, codes = CHROMA_DC_COEFF_TOKEN_LEN, CHROMA_DC_COEFF_TOKEN_BITS
    elif maxcoeff == 8:
        lengths, codes = CHROMA422_DC_COEFF_TOKEN_LEN, CHROMA422_DC_COEFF_TOKEN_BITS
    else:
        cat = 0 if nc < 2 else 1 if nc < 4 else 2 if nc < 8 else 3
        lengths, codes = COEFF_TOKEN_LEN[cat], COEFF_TOKEN_BITS[cat]
    b.u(codes[4*total+trailing], lengths[4*total+trailing])
    if not total:
        return
    for v in levels[:trailing]:
        b.u(v < 0)
    suffix = int(total > 10 and trailing < 3)
    for i, v in enumerate(levels[trailing:]):
        code = 2*abs(v) - 2 + (v < 0)
        if i == 0 and trailing < 3:
            code -= 2
        if suffix == 0 and code < 14:
            prefix, size, value = code, 0, 0
        elif suffix == 0 and code < 30:
            prefix, size, value = 14, 4, code - 14
        elif suffix and code >> suffix < 15:
            prefix, size, value = code >> suffix, suffix, code & ((1 << suffix)-1)
        else:
            prefix = 15
            base = (15 << suffix) if suffix else 30
            while code - base >= 1 << (prefix-3):
                prefix += 1
                base = ((15 << suffix) if suffix else 30) + (1 << (prefix-3)) - 4096
            size, value = prefix-3, code-base
        b.s += "0" * prefix + "1"
        if size:
            b.u(value, size)
        if suffix == 0:
            suffix = 1
        if suffix < 6 and abs(v) > (3 << (suffix-1)):
            suffix += 1
    zeros = positions[0]+1-total
    if total < maxcoeff:
        if maxcoeff == 4:
            lengths, codes = CHROMA_DC_TOTAL_ZEROS_LEN, CHROMA_DC_TOTAL_ZEROS_BITS
        elif maxcoeff == 8:
            lengths, codes = CHROMA422_DC_TOTAL_ZEROS_LEN, CHROMA422_DC_TOTAL_ZEROS_BITS
        else:
            lengths, codes = TOTAL_ZEROS_LEN, TOTAL_ZEROS_BITS
        b.u(codes[total-1][zeros], lengths[total-1][zeros])
    for a, c in zip(positions, positions[1:]):
        if not zeros:
            break
        run = a-c-1
        row = min(zeros, 7)-1
        b.u(RUN_BITS[row][run], RUN_LEN[row][run])
        zeros -= run


def samples_expected(values, depth, mode="i16", chroma=1):
    result = bytearray(flat_frame(chroma=chroma, depth=depth))
    for index, value in values.items():
        x, y = SCAN4[index] % 4, SCAN4[index] // 4
        if mode == "i16":
            x, y = 4*x, 4*y
        off = y*16+x
        # add_pixels4_clear stores directly into an 8/16-bit sample,
        # including modulo conversion for deliberately oversized residuals.
        value = ((1 << (depth-1)) + value) % (256 if depth == 8 else 65536)
        if depth == 8:
            result[off] = value
        else:
            result[2*off:2*off+2] = struct.pack("<H", value)
    return bytes(result)


VALUES = [{0: 1}, {0: -1}, {0: 2}, {0: 8}, {0: -16}, {0: 17}, {0: 100},
          {0: 2200}, {0: -4400}, {0: 1, 3: -1}, {0: 2, 10: 1, 15: -1},
          {i: (1 if i % 2 else -1) for i in range(16)},
          {i: (i+2) * (-1 if i%2 else 1) for i in range(16)}]


@pytest.mark.parametrize("depth", [8, 10, 12])
@pytest.mark.parametrize("values", VALUES)
def test_cavlc_dc_lossless(run_cli, tmp_path, depth, values):
    b = header(qp_delta=-26-6*(depth-8)).ue(3).ue(0).se(0)
    cavlc(b, values)
    stream = sps(depth=depth, bypass=True, profile=244) + pps()
    stream += nal(5, b.bytes())
    decode(run_cli, tmp_path, stream, samples_expected(values, depth), ("-err_detect", "explode"))


@pytest.mark.parametrize("depth,chroma", [(d, c) for d in (8, 10, 12) for c in (0, 1, 2, 3)])
@pytest.mark.parametrize("level", [1, -1, 16])
def test_cavlc_4x4_lossless(run_cli, tmp_path, depth, chroma, level):
    b = header(qp_delta=-26-6*(depth-8)).ue(0)
    b.s += "1" * 16
    if chroma in (1, 2):
        b.ue(0)
    b.ue(29 if chroma in (1, 2) else 10).se(0)  # CBP 1
    for _ in range(3 if chroma == 3 else 1):
        cavlc(b, {0: level})
        for _ in range(3):
            cavlc(b, {})
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps()
    stream += nal(5, b.bytes())
    expected = samples_expected({0: level}, depth, "i4", chroma)
    if chroma == 3:
        expected = expected[:256*(1 if depth == 8 else 2)] * 3
    decode(run_cli, tmp_path, stream, expected, ("-err_detect", "explode"))


def residual_cabac(c, values, *, cat=0, field=False, cbf=True, ctx=88, maxcoeff=16):
    if cbf:
        c.bin(ctx, bool(values))
    if not values:
        return
    sig = ([105, 120, 134, 149, 152, 402, 484, 499, 513, 660, 528, 543, 557, 718] if not field else
           [277, 292, 306, 321, 324, 436, 776, 791, 805, 675, 820, 835, 849, 733])[cat]
    last = ([166, 181, 195, 210, 213, 417, 572, 587, 601, 690, 616, 631, 645, 748] if not field else
            [338, 353, 367, 382, 385, 451, 864, 879, 893, 699, 908, 923, 937, 757])[cat]
    absolute = [227, 237, 247, 257, 266, 426, 952, 962, 972, 708, 982, 992, 1002, 766][cat]
    for i in range(maxcoeff-1):
        c.bin(sig+i, i in values)
        if i in values:
            c.bin(last+i, i == max(values))
            if i == max(values):
                break
    node = 0
    for i in sorted(values, reverse=True):
        level = abs(values[i])
        c.bin(absolute + [1, 2, 3, 4, 0, 0, 0, 0][node], level > 1)
        if level > 1:
            ctx = absolute + [5, 5, 5, 5, 6, 7, 8, 9][node]
            for j in range(2, min(level, 15)):
                c.bin(ctx, 1)
            if level < 15:
                c.bin(ctx, 0)
            else:
                code = level-14
                k = code.bit_length()-1
                for _ in range(k):
                    c.bypass(1)
                c.bypass(0)
                for v in format(code, "b")[1:]:
                    c.bypass(int(v))
            node = [4, 4, 4, 4, 5, 6, 7, 7][node]
        else:
            node = [1, 2, 3, 3, 4, 5, 6, 7][node]
        c.bypass(values[i] < 0)


@pytest.mark.parametrize("depth", [8, 10, 12])
@pytest.mark.parametrize("values", VALUES)
def test_cabac_dc_lossless(run_cli, tmp_path, depth, values):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0).bin(64, 0).bin(60, 0)
    residual_cabac(c, values)
    stream = sps(depth=depth, bypass=True, profile=244) + pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    decode(run_cli, tmp_path, stream, samples_expected(values, depth), ("-err_detect", "explode"))


@pytest.mark.parametrize("coding", ["cabac", "cavlc"])
@pytest.mark.parametrize("mode", ["i4", "i8"])
@pytest.mark.parametrize("depth,chroma", [(d, c) for d in (8, 10, 12) for c in (1, 2, 3)])
@pytest.mark.parametrize("level", [1, -1, 16])
def test_residual_transform_sizes(run_cli, tmp_path, coding, mode, depth, chroma, level):
    b = header(qp_delta=-26-6*(depth-8))
    planes = 3 if chroma == 3 else 1
    if coding == "cavlc":
        b.ue(0)
        if mode == "i8":
            b.u(1)
        b.s += "1" * (4 if mode == "i8" else 16)
        if chroma != 3:
            b.ue(0)
        b.ue(10 if chroma == 3 else 29).se(0)
        for _ in range(planes):
            cavlc(b, {0: level})
            for _ in range(3):
                cavlc(b, {})
        payload = b.bytes()
    else:
        c = Cabac(qp=0)
        c.bin(3, 0)
        if mode == "i8":
            c.bin(399, 1)
        for _ in range(4 if mode == "i8" else 16):
            c.bin(68, 1)
        if chroma != 3:
            c.bin(64, 0)
        for ctx, bit in [(73, 1), (73, 0), (73, 0), (76, 0)]:
            c.bin(ctx, bit)
        if chroma != 3:
            c.bin(77, 0)
        c.bin(60, 0)
        for plane in range(planes):
            if mode == "i8":
                residual_cabac(c, {0: level}, cat=(5, 9, 13)[plane],
                               cbf=chroma == 3, ctx=(1015, 1019, 1023)[plane], maxcoeff=64)
            else:
                cat, base = (2, 8, 12)[plane], (93, 468, 480)[plane]
                residual_cabac(c, {0: level}, cat=cat, ctx=base+3)
                c.bin(base+3, 0).bin(base+3, 0).bin(base, 0)
        payload = cabac_slice(b, c)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=coding == "cabac", transform=mode == "i8") + nal(5, payload)
    expected = samples_expected({0: level}, depth, "i4", chroma)
    if chroma == 3:
        expected = expected[:256*(1 if depth == 8 else 2)] * 3
    decode(run_cli, tmp_path, stream, expected, ("-err_detect", "explode"))


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("depth,chroma", [(d, c) for d in (8, 10, 12) for c in (1, 2)])
@pytest.mark.parametrize("level", [1, -1, 16])
def test_chroma_dc_lossless(run_cli, tmp_path, coding, depth, chroma, level):
    b = header(qp_delta=-26-6*(depth-8))
    if coding == "cavlc":
        b.ue(7).ue(0).se(0)
        cavlc(b, {})
        for _ in range(2):
            cavlc(b, {0: level}, maxcoeff=4*chroma)
        payload = b.bytes()
    else:
        c = Cabac(qp=0)
        c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 0).bin(9, 1).bin(10, 0)
        c.bin(64, 0).bin(60, 0).bin(88, 0)
        for _ in range(2):
            # First coefficient uses offset zero for both 2x2 and 2x4 scans.
            residual_cabac(c, {0: level}, cat=3, ctx=100, maxcoeff=4*chroma)
        payload = cabac_slice(b, c)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=coding == "cabac") + nal(5, payload)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for off in (256*size, (256+64*chroma)*size):
        sample = (1 << (depth-1)) + level
        expected[off:off+size] = bytes([sample]) if size == 1 else struct.pack("<H", sample)
    decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))

COEFF_TOKEN_LEN = [[1, 0, 0, 0, 6, 2, 0, 0, 8, 6, 3, 0, 9, 8, 7, 5, 10, 9, 8, 6, 11, 10, 9, 7, 13, 11, 10, 8, 13, 13, 11, 9, 13, 13, 13, 10, 14, 14, 13, 11, 14, 14, 14, 13, 15, 15, 14, 14, 15, 15, 15, 14, 16, 15, 15, 15, 16, 16, 16, 15, 16, 16, 16, 16, 16, 16, 16, 16], [2, 0, 0, 0, 6, 2, 0, 0, 6, 5, 3, 0, 7, 6, 6, 4, 8, 6, 6, 4, 8, 7, 7, 5, 9, 8, 8, 6, 11, 9, 9, 6, 11, 11, 11, 7, 12, 11, 11, 9, 12, 12, 12, 11, 12, 12, 12, 11, 13, 13, 13, 12, 13, 13, 13, 13, 13, 14, 13, 13, 14, 14, 14, 13, 14, 14, 14, 14], [4, 0, 0, 0, 6, 4, 0, 0, 6, 5, 4, 0, 6, 5, 5, 4, 7, 5, 5, 4, 7, 5, 5, 4, 7, 6, 6, 4, 7, 6, 6, 4, 8, 7, 7, 5, 8, 8, 7, 6, 9, 8, 8, 7, 9, 9, 8, 8, 9, 9, 9, 8, 10, 9, 9, 9, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10], [6, 0, 0, 0, 6, 6, 0, 0, 6, 6, 6, 0, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6]]
COEFF_TOKEN_BITS = [[1, 0, 0, 0, 5, 1, 0, 0, 7, 4, 1, 0, 7, 6, 5, 3, 7, 6, 5, 3, 7, 6, 5, 4, 15, 6, 5, 4, 11, 14, 5, 4, 8, 10, 13, 4, 15, 14, 9, 4, 11, 10, 13, 12, 15, 14, 9, 12, 11, 10, 13, 8, 15, 1, 9, 12, 11, 14, 13, 8, 7, 10, 9, 12, 4, 6, 5, 8], [3, 0, 0, 0, 11, 2, 0, 0, 7, 7, 3, 0, 7, 10, 9, 5, 7, 6, 5, 4, 4, 6, 5, 6, 7, 6, 5, 8, 15, 6, 5, 4, 11, 14, 13, 4, 15, 10, 9, 4, 11, 14, 13, 12, 8, 10, 9, 8, 15, 14, 13, 12, 11, 10, 9, 12, 7, 11, 6, 8, 9, 8, 10, 1, 7, 6, 5, 4], [15, 0, 0, 0, 15, 14, 0, 0, 11, 15, 13, 0, 8, 12, 14, 12, 15, 10, 11, 11, 11, 8, 9, 10, 9, 14, 13, 9, 8, 10, 9, 8, 15, 14, 13, 13, 11, 14, 10, 12, 15, 10, 13, 12, 11, 14, 9, 12, 8, 10, 13, 8, 13, 7, 9, 12, 9, 12, 11, 10, 5, 8, 7, 6, 1, 4, 3, 2], [3, 0, 0, 0, 0, 1, 0, 0, 4, 5, 6, 0, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63]]
TOTAL_ZEROS_LEN = [[1, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 9], [3, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 6, 6, 6, 6], [4, 3, 3, 3, 4, 4, 3, 3, 4, 5, 5, 6, 5, 6], [5, 3, 4, 4, 3, 3, 3, 4, 3, 4, 5, 5, 5], [4, 4, 4, 3, 3, 3, 3, 3, 4, 5, 4, 5], [6, 5, 3, 3, 3, 3, 3, 3, 4, 3, 6], [6, 5, 3, 3, 3, 2, 3, 4, 3, 6], [6, 4, 5, 3, 2, 2, 3, 3, 6], [6, 6, 4, 2, 2, 3, 2, 5], [5, 5, 3, 2, 2, 2, 4], [4, 4, 3, 3, 1, 3], [4, 4, 2, 1, 3], [3, 3, 1, 2], [2, 2, 1], [1, 1]]
TOTAL_ZEROS_BITS = [[1, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2, 1], [7, 6, 5, 4, 3, 5, 4, 3, 2, 3, 2, 3, 2, 1, 0], [5, 7, 6, 5, 4, 3, 4, 3, 2, 3, 2, 1, 1, 0], [3, 7, 5, 4, 6, 5, 4, 3, 3, 2, 2, 1, 0], [5, 4, 3, 7, 6, 5, 4, 3, 2, 1, 1, 0], [1, 1, 7, 6, 5, 4, 3, 2, 1, 1, 0], [1, 1, 5, 4, 3, 3, 2, 1, 1, 0], [1, 1, 1, 3, 3, 2, 2, 1, 0], [1, 0, 1, 3, 2, 1, 1, 1], [1, 0, 1, 3, 2, 1, 1], [0, 1, 1, 2, 1, 3], [0, 1, 1, 1, 1], [0, 1, 1, 1], [0, 1, 1], [0, 1]]
RUN_LEN = [[1, 1], [1, 2, 2], [2, 2, 2, 2], [2, 2, 2, 3, 3], [2, 2, 3, 3, 3, 3], [2, 3, 3, 3, 3, 3, 3], [3, 3, 3, 3, 3, 3, 3, 4, 5, 6, 7, 8, 9, 10, 11]]
RUN_BITS = [[1, 0], [1, 1, 0], [3, 2, 1, 0], [3, 2, 1, 1, 0], [3, 2, 3, 2, 1, 0], [3, 0, 1, 3, 2, 5, 4], [7, 6, 5, 4, 3, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1]]
CHROMA_DC_COEFF_TOKEN_LEN = [2, 0, 0, 0, 6, 1, 0, 0, 6, 6, 3, 0, 6, 7, 7, 6, 6, 8, 8, 7]
CHROMA_DC_COEFF_TOKEN_BITS = [1, 0, 0, 0, 7, 1, 0, 0, 4, 6, 1, 0, 3, 3, 2, 5, 2, 3, 2, 0]
CHROMA422_DC_COEFF_TOKEN_LEN = [1, 0, 0, 0, 7, 2, 0, 0, 7, 7, 3, 0, 9, 7, 7, 5, 9, 9, 7, 6, 10, 10, 9, 7, 11, 11, 10, 7, 12, 12, 11, 10, 13, 12, 12, 11]
CHROMA422_DC_COEFF_TOKEN_BITS = [1, 0, 0, 0, 15, 1, 0, 0, 14, 13, 1, 0, 7, 12, 11, 1, 6, 5, 10, 1, 7, 6, 4, 9, 7, 6, 5, 8, 7, 6, 5, 4, 7, 5, 4, 4]
CHROMA_DC_TOTAL_ZEROS_LEN = [[1, 2, 3, 3], [1, 2, 2, 0], [1, 1, 0, 0]]
CHROMA_DC_TOTAL_ZEROS_BITS = [[1, 1, 1, 0], [1, 1, 0, 0], [1, 0, 0, 0]]
CHROMA422_DC_TOTAL_ZEROS_LEN = [[1, 3, 3, 4, 4, 4, 5, 5], [3, 2, 3, 3, 3, 3, 3], [3, 3, 2, 2, 3, 3], [3, 2, 2, 2, 3], [2, 2, 2, 2], [2, 2, 1], [1, 1]]
CHROMA422_DC_TOTAL_ZEROS_BITS = [[1, 2, 3, 2, 3, 1, 1, 0], [0, 1, 1, 4, 5, 6, 7], [0, 1, 1, 2, 6, 7], [6, 0, 1, 2, 7], [0, 1, 2, 3], [0, 1, 1], [0, 1]]
