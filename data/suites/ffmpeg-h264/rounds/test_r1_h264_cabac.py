"""CABAC arithmetic encoder and standard context tables for tiny test pictures."""
import base64
import zlib
import pytest
from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pps, sps


class Cabac:
    def __init__(self, kind=2, init=0, qp=26):
        start = 0 if kind == 2 else 2048 * (init + 1)
        self.states = []
        for i in range(1024):
            m, n = INIT[start+2*i:start+2*i+2]
            m = m if m < 128 else m - 256
            n = n if n < 128 else n - 256
            pre = 2 * ((m * qp >> 4) + n) - 127
            pre ^= pre >> 31
            self.states.append(pre if pre <= 124 else 124 + (pre & 1))
        self.low, self.range, self.pending = 0, 510, 0
        self.bits = ""

    def put(self, v):
        self.bits += str(v) + str(1-v) * self.pending
        self.pending = 0

    def renorm(self):
        while self.range < 256:
            if self.low < 256:
                self.put(0)
            elif self.low < 512:
                self.pending += 1
                self.low -= 256
            else:
                self.put(1)
                self.low -= 512
            self.low *= 2
            self.range *= 2

    def bin(self, ctx, v):
        st = self.states[ctx]
        lps = TABLES[512 + 2 * (self.range & 192) + st]
        if v == st & 1:
            self.range -= lps
            self.states[ctx] = TABLES[1024 + 128 + st]
        else:
            self.low += self.range - lps
            self.range = lps
            self.states[ctx] = TABLES[1024 + 127 - st]
        self.renorm()
        return self

    def bypass(self, v):
        self.low = 2 * self.low + (self.range if v else 0)
        if self.low < 512:
            self.put(0)
        elif self.low < 1024:
            self.pending += 1
            self.low -= 512
        else:
            self.put(1)
            self.low -= 1024
        return self

    def terminate(self, v):
        self.range -= 2
        if v:
            self.low += self.range
            self.range = 2
        self.renorm()
        if v:
            self.put(self.low >> 9)
            self.bits += format(((self.low >> 7) & 3) | 1, "02b")
        return self

    def bytes(self):
        b = Bits()
        b.s = self.bits[1:]  # firstBitFlag is discarded
        return b.bytes(stop=False)


def cabac_slice(b, c):
    while len(b.s) % 8:
        b.u(1)  # cabac_alignment_one_bit
    return b.bytes(stop=False) + c.terminate(1).bytes() + b"\x00\x00"


def i_flat(c, mode, chroma=1):
    c.bin(3, mode == "i16")
    if mode == "i16":
        c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
    else:
        if mode == "i8":
            c.bin(399, 1)
        for _ in range(4 if mode == "i8" else 16):
            c.bin(68, 1)
    if chroma in (1, 2):
        c.bin(64, 0)
    if mode == "i16":
        c.bin(60, 0).bin(88, 0)
        if chroma == 3:
            c.bin(463, 0).bin(475, 0)
    else:
        for ctx in (73, 74, 75, 76):
            c.bin(ctx, 0)
        if chroma in (1, 2):
            c.bin(77, 0)


@pytest.mark.parametrize("mode", ["i4", "i8", "i16"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in range(4) for d in (8, 10, 12)])
def test_cabac_intra(run_cli, tmp_path, mode, chroma, depth):
    c = Cabac()
    i_flat(c, mode, chroma)
    stream = sps(chroma=chroma, depth=depth) + pps(cabac=True, transform=mode == "i8")
    stream += nal(5, cabac_slice(header(), c))
    decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth),
           ("-err_detect", "explode"))


@pytest.mark.parametrize("init", [0, 1, 2])
@pytest.mark.parametrize("kind", [0, 1])
@pytest.mark.parametrize("skip", [False, True])
def test_cabac_inter(run_cli, tmp_path, init, kind, skip):
    c = Cabac()
    i_flat(c, "i4")
    stream = sps() + pps(cabac=True)
    stream += nal(5, cabac_slice(header(), c))
    c = Cabac(0, init)
    c.bin(11, 1)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=4, cabac=True, cabac_init=init), c))
    c = Cabac(kind, init)
    c.bin(11 if kind == 0 else 24, skip)
    if not skip:
        if kind == 0:
            c.bin(14, 0).bin(15, 0).bin(16, 0).bin(40, 0).bin(47, 0)
        else:
            c.bin(27, 0)  # B direct
        for ctx in (73, 74, 75, 76):
            c.bin(ctx, 0)
        c.bin(77, 0)
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2, ref=0,
                                      cabac=True, cabac_init=init), c), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame()*3, ("-err_detect", "explode"))

INIT = zlib.decompress(base64.b64decode(
    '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'
    'N/QK912c+l1if/SJn47/BSFryjI='
))

TABLES = zlib.decompress(base64.b64decode(
    'eJzj5GBnZwMCVihgQQPMBAAThYBxgAHDCAcNYFBdXVKSn5+ZmZISHx8VFRoaGOjr6+np6urkZGdnbW1hYWpqbGxgoKenra2pqa6u'
    'qqqsrKiooCAnJysrLS0lJSEhLi4mJioqIiIsLCQkKCggwM/PBwS8vDxAwA0EXEDACQQcQMAOBmxgwMS0YcPy5fPmTZvW19fe3tBQ'
    'VVVSkpeXkZGcHBcXGRkaGhDg4+Ph4erq6Ahzh5GRgYGuLrI75OXl5GRkiHUHJyeyO5iYLlw4enT37k2bVq5csGDGjAkTOjubmqqr'
    'S0sRoREWhggNe3uQK8zM8IWGpCSmK0DuwBYaTEwfPjx+fOPG2bOHD+/cuX79smXUCQtJSeLCgompvs7Xx9fH2wsEPT1A0N0NBF1d'
    'XF2cnUDQ0cHRwd7O1gYEra2srSwtzM3MzUxNTE2MjQwNDA309XR1dHW0tbS11NXU1VRVVFUUFRQV5OXk5aSlpKUkJcTFxMWEhYSF'
    'BAX4+Xh5uLk4OTg5WFlYWZiZgJmPkYmZhZWNnYOTi5uHl49fQFBIWERUTFxCUkpaRlZOXkFRSVlFVU1dQ1NLW0dXT9/A0MjYxNTM'
    '3MLSytrG1s7ewdHJ2cXVzd3D08vbx9fPPyAwKDgkNCw8IjIqOiY2Lj4hMSk5JTUtPSMzKzsnNy+/oLCouKS0rLyisqq6pramtq6e'
    'Aa08QC+fYOUcrDwElZGglAtKPcBEBAB2A6ur'
))

