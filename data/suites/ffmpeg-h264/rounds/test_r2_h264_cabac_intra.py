import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice


def intra_type(c, kind, mode, chroma_cbp=0, vertical=False):
    if kind == 2:
        c.bin(3, mode == "i16")
        state, intra = 5, 1
    elif kind == 0:
        c.bin(11, 0).bin(14, 1).bin(17, mode == "i16")
        state, intra = 17, 0
    else:
        c.bin(24, 0).bin(27, 1).bin(30, 1)
        for ctx, bit in ((31, 1), (32, 1), (32, 0), (32, 1)):
            c.bin(ctx, bit)
        c.bin(32, mode == "i16")
        state, intra = 32, 0
    if mode == "i16":
        c.terminate(0).bin(state+1, 0).bin(state+2, bool(chroma_cbp))
        if chroma_cbp:
            c.bin(state+2+intra, chroma_cbp == 2)
        c.bin(state+3+intra, not vertical).bin(state+3+2*intra, 0)


@pytest.mark.parametrize("kind", [0, 1])
@pytest.mark.parametrize("mode", ["i4", "i8", "i16"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (0, 1, 2, 3) for d in (8, 10)])
def test_cabac_intra_inside_inter_slices(run_cli, tmp_path, kind, mode, chroma, depth):
    stream = sps(chroma=chroma, depth=depth) + pps(transform=mode == "i8")
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += pps(cabac=True, transform=mode == "i8")
    c = Cabac(kind)
    intra_type(c, kind, mode)
    if mode != "i16":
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
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2, ref=0, cabac=True), c), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)*3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10, 12, 14])
@pytest.mark.parametrize("delta", [1, -1, 26, -26, 50, -50, 100, -100])
def test_cabac_qp_delta_wrap_and_limit(run_cli, tmp_path, depth, delta):
    stream = sps(depth=depth) + pps() + nal(5, pcm(header(), depth=depth).bytes()) + pps(cabac=True)
    c = Cabac()
    intra_type(c, 2, "i16")
    c.bin(64, 0).bin(60, 1)
    code = 2*delta-1 if delta > 0 else -2*delta
    for i in range(1, code):
        c.bin(62 if i == 1 else 63, 1)
    c.bin(62 if code == 1 else 63, 0).bin(88, 0)
    stream += nal(1, cabac_slice(header(idr=False, frame=1, poc=2), c))
    stream += pps() + nal(5, pcm(header(), depth=depth).bytes())
    valid = code <= 2*(51+6*(depth-8))
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)*(3 if valid else 2), ("-err_detect", "explode"))
    if valid:
        assert r.stderr == ""
    else:
        assert "cabac decode of qscale diff failed at 0 0" in r.stderr


@pytest.mark.parametrize("kind", [0, 1, 2])
@pytest.mark.parametrize("mode", ["i4", "i16", "gray_chroma"])
def test_cabac_invalid_intra_prediction(run_cli, tmp_path, kind, mode):
    chroma = 0 if mode == "gray_chroma" else 1
    stream = sps(chroma=chroma) + pps() + nal(5, pcm(header(), chroma=chroma).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes()) + pps(cabac=True)
    c = Cabac(kind)
    intra_type(c, kind, "i16" if mode != "i4" else "i4", chroma_cbp=int(mode == "gray_chroma"), vertical=mode != "gray_chroma")
    if mode == "i4":
        for _ in range(16):
            c.bin(68, 0).bin(69, 0).bin(69, 0).bin(69, 0)
    elif mode == "gray_chroma":
        c.bin(60, 0).bin(88, 0)
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2, ref=0, cabac=True), c), ref=0)
    stream += pps() + nal(5, pcm(header(), chroma=chroma).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma)*3, ("-err_detect", "explode"))
    assert ("gray chroma" if mode == "gray_chroma" else "top block unavailable for requested intra mode") in r.stderr
