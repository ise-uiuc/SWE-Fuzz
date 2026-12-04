"""DC shortcuts and general inverse transforms have distinct CLI pixel results."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r5_h264_reconstruction import put_sample
from test_r1_h264_intra_modes import modes


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("kind", [0, 2])
@pytest.mark.parametrize("block", [4, 8])
@pytest.mark.parametrize("coeffs", ["dc", "ac", "both"])
def test_last_intra_or_inter_block_inverse_transform(run_cli, tmp_path, chroma, depth,
                                                    kind, block, coeffs):
    stream = sps(width=2, height=2, chroma=chroma, depth=depth) + pps(transform=block == 8)
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    if kind == 0:
        b = header()
        for _ in range(4):
            pcm(b, chroma=chroma, depth=depth)
        stream += nal(5, b.bytes())
    b = header(kind=kind, idr=kind == 2, frame=int(kind == 0), poc=2*int(kind == 0))
    for _ in range(3):
        if kind == 2:
            pcm(b, chroma=chroma, depth=depth)
        else:
            b.ue(0).ue(0).se(0).se(0).ue(0)
    if kind == 2:
        b.ue(0)
        if block == 8:
            b.u(1)
        b.s += "1" * (4 if block == 8 else 16)
        if chroma != 3:
            b.ue(0)
        b.ue(13 if chroma == 3 else 32)  # Intra CBP=8.
    else:
        b.ue(0).ue(0).se(0).se(0).ue(4 if chroma == 3 else 5)
        if block == 8:
            b.u(1)
    b.se(0)
    for _ in range(3 if chroma == 3 else 1):
        if block == 4:
            for _ in range(3):
                cavlc(b, {})
            values = ({0: 16} if coeffs == "dc" else {1: 1} if coeffs == "ac"
                      else {0: 16, 1: 1})
            cavlc(b, values)
        else:
            # CAVLC interleaves the 8x8 scan among four coeff_token blocks.
            cavlc(b, {0: 16} if coeffs in ("dc", "both") else {})
            cavlc(b, {0: 1} if coeffs in ("ac", "both") else {})
            cavlc(b, {})
            cavlc(b, {})
    stream += nal(5 if kind == 2 else 1, b.bytes())
    # H.264 8.5: QP=26+6*(depth-8), flat scaling matrix=16.
    # The first horizontal AC basis is (1,1/2,-1/2,-1) for 4x4,
    # and (3/2,5/4,3/4,3/8,-3/8,-3/4,-5/4,-3/2) for 8x8.
    scale = 1 << (depth-8)
    dc = (3328 if block == 4 else 1664)*scale if coeffs in ("dc", "both") else 0
    ac = ([256, 128, -128, -256] if block == 4 else
          [144, 120, 72, 36, -36, -72, -120, -144])
    for plane in range(3 if chroma == 3 else 1):
        for y in range(32-block, 32):
            for x in range(block):
                delta = (dc + (ac[x]*scale if coeffs in ("ac", "both") else 0) + 32) >> 6
                put_sample(expected, plane*1024+y*32+32-block+x,
                           (1 << (depth-1))+delta, depth)
    r = decode(run_cli, tmp_path, stream,
               (flat_frame(32, 32, chroma, depth) if kind == 0 else b"")+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("block", [4, 8])
@pytest.mark.parametrize("direction", [0, 1])
@pytest.mark.parametrize("profile", [100, 244])
@pytest.mark.parametrize("build", [1, 160])
def test_directional_transform_bypass_last_block(run_cli, tmp_path, chroma, depth,
                                               block, direction, profile, build):
    stream = sps(width=2, height=2, chroma=chroma, depth=depth,
                 bypass=True, profile=profile) + pps(transform=block == 8)
    b = header(qp_delta=-26-6*(depth-8))
    for _ in range(3):
        pcm(b, chroma=chroma, depth=depth)
    b.ue(0)
    if block == 8:
        b.u(1)
    modes(b, direction, block == 8)
    if chroma != 3:
        b.ue(0)
    b.ue(13 if chroma == 3 else 32).se(0)
    for _ in range(3 if chroma == 3 else 1):
        for part in range(4):
            cavlc(b, {0: 1} if part == (3 if block == 4 else 0) else {})
    stream += nal(5, b.bytes())
    expected = bytearray(flat_frame(32, 32, chroma, depth))
    origin = 32-block
    coords = ([(origin, y) for y in range(origin, 32)] if direction == 0 else
              [(x, origin) for x in range(origin, 32)]) if profile == 244 else [(origin, origin)]
    for plane in range(3 if chroma == 3 else 1):
        for x, y in coords:
            put_sample(expected, plane*1024+y*32+x, (1 << (depth-1))+1, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected),
               ("-x264_build", str(build), "-err_detect", "explode"))
    assert r.stderr == ""
