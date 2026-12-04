"""Deblocking must preserve a constant image across unlike neighbor QPs."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc


@pytest.mark.parametrize("mbaff,fields", [(False, "frame")]+
                         [(True, f) for f in ("frame", "field", "columns", "rows", "checker")])
@pytest.mark.parametrize("quantizers", ["columns", "rows", "checker", "top", "bottom"])
def test_low_qp_next_to_high_qp(run_cli, tmp_path, mbaff, fields, quantizers):
    width, height = 3, (6 if mbaff else 3)
    b = header(frame_only=not mbaff, deblock=0)
    qp = 26
    for address in range(width*height):
        if mbaff:
            pair, parity = divmod(address, 2)
            x, pair_y = pair % width, pair // width
            y = 2*pair_y+parity
            if parity == 0:
                field = {"frame": 0, "field": 1, "columns": x % 2,
                         "rows": pair_y % 2, "checker": (x+pair_y) % 2}[fields]
                b.u(field)
        else:
            x, y = address % width, address // width
        high = {"columns": x % 2, "rows": y % 2, "checker": (x+y) % 2,
                "top": y % 2 == 0, "bottom": y % 2 == 1}[quantizers]
        target = 51 if high else 0
        # H.264 mb_qp_delta range [-26,25], with QP wrapping modulo 52.
        delta = (target-qp+26) % 52-26
        b.ue(3).ue(0).se(delta)  # I16x16 DC prediction, empty luma DC.
        cavlc(b, {})
        qp = target
    stream = sps(width=width, height=3, frame_only=not mbaff, mbaff=mbaff)+pps()
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 16*height),
               ("-err_detect", "explode"))
    assert r.stderr == ""


def test_cavlc_inter4_deblocking_with_transform8_enabled(run_cli, tmp_path):
    stream = sps(width=3, height=3)+pps(transform=True)
    b = header(deblock=0)
    for _ in range(9):
        pcm(b)
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, deblock=0)
    for _ in range(9):
        # P_L0_16x16, ref0, zero MV, no residual or transform8 flag.
        b.ue(0).ue(0).se(0).se(0).ue(0)
    stream += nal(1, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48)*2,
               ("-err_detect", "explode"))
    assert r.stderr == ""
