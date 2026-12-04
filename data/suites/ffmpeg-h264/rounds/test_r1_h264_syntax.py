"""Small Annex B streams built from ITU-T H.264 syntax, without an encoder."""
import struct

import pytest


class Bits:
    def __init__(self):
        self.s = ""

    def u(self, value, width=1):
        self.s += format(value, f"0{width}b")
        return self

    def ue(self, value):
        code = format(value + 1, "b")
        self.s += "0" * (len(code) - 1) + code
        return self

    def se(self, value):
        return self.ue(2 * abs(value) - (value > 0))

    def align(self):
        self.s += "0" * (-len(self.s) % 8)
        return self

    def bytes(self, stop=True):
        if stop:
            self.u(1)
        self.align()
        return int(self.s, 2).to_bytes(len(self.s) // 8, "big")


def nal(kind, payload, ref=3):
    # Emulation prevention (H.264 7.3.1).
    out = bytearray()
    zeros = 0
    for v in payload:
        if zeros == 2 and v <= 3:
            out.append(3)
            zeros = 0
        out.append(v)
        zeros = zeros + 1 if v == 0 else 0
    return b"\x00\x00\x00\x01" + bytes([(ref << 5) | kind]) + out


def sps(*, chroma=1, depth=8, profile=100, poc_type=0, refs=2,
        width=1, height=1, frame_only=True, mbaff=False, crop=None,
        vui=None, bypass=False, scaling=None, sid=0, constraints=0):
    b = Bits().u(profile, 8).u(constraints, 8).u(30, 8).ue(sid)
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 144):
        b.ue(chroma)
        if chroma == 3:
            b.u(0)
        b.ue(depth - 8).ue(depth - 8).u(bypass).u(scaling is not None)
        if scaling is not None:
            b.s += scaling
    b.ue(0).ue(poc_type)
    if poc_type == 0:
        b.ue(0)
    elif poc_type == 1:
        b.u(0).se(0).se(0).ue(2).se(2).se(2)
    b.ue(refs).u(1).ue(width - 1).ue(height - 1).u(frame_only)
    if not frame_only:
        b.u(mbaff)
    b.u(1).u(crop is not None)
    if crop is not None:
        for value in crop:
            b.ue(value)
    b.u(vui is not None)
    if vui is not None:
        b.s += vui
    return nal(7, b.bytes())


def pps(*, cabac=False, weighted=False, bipred=0, deblock=True,
        transform=False, extra=False, scaling=None, chroma_offset=0,
        second_offset=0, constrained=False, redundant=False,
        order=False, refs=1, pid=0, sid=0, qp=26):
    b = Bits().ue(pid).ue(sid).u(cabac).u(order).ue(0)
    b.ue(refs - 1).ue(refs - 1).u(weighted).u(bipred, 2)
    b.se(qp - 26).se(0).se(chroma_offset).u(deblock).u(constrained).u(redundant)
    if transform or extra or scaling is not None:
        b.u(transform).u(scaling is not None)
        if scaling is not None:
            b.s += scaling
        b.se(second_offset)
    return nal(8, b.bytes())


def header(*, kind=2, idr=True, frame=0, poc=0, poc_type=0,
           first=0, pid=0, fixed=False, frame_only=True, field=None,
           order=False, redundant=False, spatial=True, deblock=1,
           alpha=0, beta=0, qp_delta=0, ref=3, marking=None,
           long_idr=False, reorder=None, weights=None, cabac=False,
           cabac_init=0, override=None):
    b = Bits().ue(first).ue(kind + 5 * fixed).ue(pid).u(frame % 16, 4)
    if not frame_only:
        b.u(field is not None)
        if field is not None:
            b.u(field)
    if idr:
        b.ue(0)
    if poc_type == 0:
        b.u(poc % 16, 4)
        if order and field is None:
            b.se(0)
    elif poc_type == 1:
        b.se(0)
        if order and field is None:
            b.se(0)
    if redundant:
        b.ue(0)
    if kind == 1:
        b.u(spatial)
    if kind in (0, 1, 3):
        b.u(override is not None)
        if override is not None:
            b.ue(override - 1)
            if kind == 1:
                b.ue(override - 1)
        for i in range(2 if kind == 1 else 1):
            b.u(reorder is not None)
            if reorder is not None:
                b.s += reorder
    if weights:
        b.s += weights
    if ref:
        if idr:
            b.u(0).u(long_idr)
        else:
            b.u(marking is not None)
            if marking is not None:
                b.s += marking
    if cabac and kind not in (2, 4):
        b.ue(cabac_init)
    b.se(qp_delta)
    if kind == 3:
        b.u(0)
    if kind in (3, 4):
        b.se(0)
    if deblock is not None:
        b.ue(deblock)
        if deblock != 1:
            b.se(alpha).se(beta)
    return b


def pcm(b, *, depth=8, chroma=1, kind=2, value=None, mbaff=False):
    if kind in (0, 1, 3):
        b.ue(0)
    if mbaff:
        b.u(0)
    b.ue(25 + (5 if kind in (0, 3) else 23 if kind == 1 else 0)).align()
    samples = (256, 384, 512, 768)[chroma]
    for _ in range(samples):
        b.u((1 << (depth - 1)) if value is None else value, depth)
    return b


def flat_frame(width=16, height=16, chroma=1, depth=8, value=None):
    count = width * height * (1.5, 1.5, 2, 3)[chroma]
    value = (1 << (depth - 1)) if value is None else value
    sample = bytes([value]) if depth == 8 else struct.pack("<H", value)
    return sample * int(count)


def decode(run_cli, tmp_path, stream, expected, options=()):
    src = tmp_path / "input.264"
    dst = tmp_path / "decoded.yuv"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "1",
                *options, "-f", "h264", "-i", str(src), "-map", "0:v:0",
                "-fps_mode", "passthrough", "-c:v", "rawvideo", "-threads", "1",
                "-f", "rawvideo", "-y", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == expected, r.stderr
    return r


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in range(4) for d in (8, 9, 10, 12, 14)])
def test_pcm_formats(run_cli, tmp_path, chroma, depth):
    stream = sps(chroma=chroma, depth=depth) + pps()
    stream += nal(5, pcm(header(), depth=depth, chroma=chroma).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth))


@pytest.mark.parametrize("poc_type", [0, 1, 2])
@pytest.mark.parametrize("mode", ["i4", "i8", "i16", "pcm", "si"])
def test_intra_prediction(run_cli, tmp_path, poc_type, mode):
    transform = mode == "i8"
    kind = 4 if mode == "si" else 2
    b = header(poc_type=poc_type, kind=kind, fixed=True)
    if mode == "pcm":
        pcm(b)
    elif mode in ("i4", "i8"):
        b.ue(0)
        if transform:
            b.u(1)
        b.s += "1" * (4 if transform else 16)
        b.ue(0).ue(3)  # chroma DC, coded_block_pattern=0
    else:
        b.ue(4 if mode == "si" else 3).ue(0).se(0).u(1)  # I16 DC, zero DC coeffs
    stream = sps(poc_type=poc_type) + pps(transform=transform, constrained=True)
    stream += nal(5, b.bytes())
    decode(run_cli, tmp_path, stream, flat_frame())


@pytest.mark.parametrize("options", [(), ("-threads", "2", "-thread_type", "frame"),
    ("-threads", "2", "-thread_type", "slice"), ("-flags", "+gray"),
    ("-flags2", "+showall+chunks"), ("-skip_loop_filter", "all"),
    ("-skip_loop_filter", "nokey"), ("-skip_loop_filter", "bidir"),
    ("-skip_loop_filter", "noref"), ("-enable_er", "0"),
    ("-enable_er", "1", "-debug", "mmco+pict"), ("-x264_build", "1")])
def test_ipb_direct_and_decoder_options(run_cli, tmp_path, options):
    stream = sps() + pps(bipred=2)
    stream += nal(5, pcm(header(deblock=0)).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4, deblock=0).ue(1).bytes())
    for spatial, poc in [(True, 2), (False, 3)]:
        stream += nal(1, header(kind=1, idr=False, frame=2, poc=poc,
                              ref=0, spatial=spatial, deblock=0).ue(1).bytes(), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame() * 4, options)


@pytest.mark.parametrize("skip,count", [("noref", 2), ("bidir", 2), ("nointra", 1), ("nokey", 1)])
def test_skip_frame(run_cli, tmp_path, skip, count):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=2, ref=0).ue(1).bytes(), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame() * count, ("-skip_frame", skip))
