"""Malformed syntax must be diagnosed and allow a later independent IDR."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc, COEFF_TOKEN_BITS, COEFF_TOKEN_LEN
from test_r1_h264_cabac import Cabac, cabac_slice


def recover(run_cli, tmp_path, bad, parameters=None, message=""):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    stream += parameters or b""
    stream += bad + nal(9, b"\xf0", ref=0)
    stream += sps() + pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2,
               ("-err_detect", "explode", "-loglevel", "debug"))
    assert message in r.stderr
    return r


@pytest.mark.parametrize("block,error", [(b, e) for b in ("dc", "i16_ac", "i4", "i8", "chroma_ac", "chroma_dc")
                                        for e in ("token", "first_prefix", "second_prefix")
                                        if (b, e) != ("chroma_dc", "token")])
def test_cavlc_invalid_residual_codes(run_cli, tmp_path, block, error):
    b = header(idr=False, frame=1, poc=2)
    if block in ("i4", "i8"):
        b.ue(0)
        if block == "i8":
            b.u(1)
        b.s += "1"*(4 if block == "i8" else 16)
        b.ue(0).ue(29).se(0)
    else:
        b.ue(15 if block == "i16_ac" else 11 if block == "chroma_ac" else 7 if block == "chroma_dc" else 3)
        b.ue(0).se(0)
        if block != "dc":
            cavlc(b, {})
        if block == "chroma_ac":
            cavlc(b, {}, maxcoeff=4)
            cavlc(b, {}, maxcoeff=4)
    if error == "token":
        # All-zero coeff_token is absent from each of the VLC tables.
        b.s += "0"*40
        message = "corrupted macroblock 0 0 (total_coeff=-1)"
    else:
        # First residual level (suffixLength=0), or second (suffixLength=1),
        # with level_prefix=29, exceeding the decoder's limit of 28.
        total = 1 if error == "first_prefix" else 2
        if block == "chroma_dc":
            from test_r1_h264_residual import CHROMA_DC_COEFF_TOKEN_BITS as codes, CHROMA_DC_COEFF_TOKEN_LEN as lengths
        else:
            codes, lengths = COEFF_TOKEN_BITS[0], COEFF_TOKEN_LEN[0]
        b.u(codes[4*total], lengths[4*total])
        if total == 2:
            b.u(1)  # level=2, then suffixLength=1
        b.s += "0"*29 + "1" + "0"*32
        message = "Invalid level prefix"
    recover(run_cli, tmp_path, nal(1, b.bytes()), pps(transform=block == "i8"), message)


def test_cavlc_too_many_ac_coefficients(run_cli, tmp_path):
    b = header(idr=False, frame=1, poc=2).ue(15).ue(0).se(0)
    cavlc(b, {})  # DC
    b.u(COEFF_TOKEN_BITS[0][67], COEFF_TOKEN_LEN[0][67])
    recover(run_cli, tmp_path, nal(1, b.bytes()), message="corrupted macroblock 0 0 (total_coeff=16)")


@pytest.mark.parametrize("kind,shape", [(0, i) for i in range(4)] + [(1, i) for i in (1, 2, 3, 4, 5, 6, 7, 22)])
def test_cavlc_out_of_range_reference_index(run_cli, tmp_path, kind, shape):
    stream = sps(refs=4) + pps(refs=3) + nal(5, pcm(header()).bytes())
    for frame, poc in ((1, 2), (2, 8)):
        stream += nal(1, pcm(header(idr=False, frame=frame, poc=poc)).bytes())
    b = header(kind=kind, idr=False, frame=3, poc=4, override=3).ue(0).ue(shape)
    if shape in (3,) and kind == 0 or shape == 22 and kind == 1:
        for _ in range(4):
            b.ue(0 if kind == 0 else 1)
    b.ue(3)
    stream += nal(1, b.bytes()) + nal(9, b"\xf0", ref=0)
    stream += pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*4, ("-err_detect", "explode"))
    assert "ref 3 overflow" in r.stderr


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("mode", ["i4", "i8", "i16", "chroma"])
def test_prediction_requires_available_neighbors(run_cli, tmp_path, coding, mode):
    b = header(idr=False, frame=1, poc=2)
    if coding == "cavlc":
        b.ue(1 if mode == "i16" else 3 if mode == "chroma" else 0)
        if mode in ("i4", "i8"):
            if mode == "i8":
                b.u(1)
            b.u(0).u(0, 3)
            b.s += "1"*(3 if mode == "i8" else 15)
        b.ue(2 if mode == "chroma" else 0)
        payload = b.bytes()
    else:
        c = Cabac()
        c.bin(3, mode in ("i16", "chroma"))
        if mode in ("i16", "chroma"):
            c.terminate(0).bin(6, 0).bin(7, 0).bin(9, mode == "chroma").bin(10, 0)
        else:
            if mode == "i8":
                c.bin(399, 1)
            c.bin(68, 0).bin(69, 0).bin(69, 0).bin(69, 0)
            for _ in range(3 if mode == "i8" else 15):
                c.bin(68, 1)
        if mode == "chroma":
            c.bin(64, 1).bin(67, 1).bin(67, 0)
        payload = cabac_slice(b, c)
    recover(run_cli, tmp_path, nal(1, payload), pps(cabac=coding == "cabac", transform=mode == "i8"),
            "top block unavailable for requested intra mode")


@pytest.mark.parametrize("chroma", [0, 3])
@pytest.mark.parametrize("case", ["gray_chroma", "cbp"])
def test_cavlc_forbidden_chroma_syntax(run_cli, tmp_path, chroma, case):
    b = header(idr=False, frame=1, poc=2).ue(7 if case == "gray_chroma" else 0)
    if case == "cbp":
        b.s += "1"*16
        b.ue(16)
    recover(run_cli, tmp_path, nal(1, b.bytes()), sps(chroma=chroma)+pps(),
            "gray chroma" if case == "gray_chroma" else "cbp too large (16) at 0 0")
