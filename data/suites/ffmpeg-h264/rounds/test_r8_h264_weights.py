"""Weight-table failures and diagnostic branches in native slice setup."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_weight_fields import weights
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("component", ["luma_weight", "luma_offset", "cb_weight", "cb_offset", "cr_weight", "cr_offset"])
@pytest.mark.parametrize("kind", [0, 1])
def test_weight_table_requires_signed_eight_bit_values(run_cli, tmp_path, component, kind):
    params = (sps(), pps(weighted=kind == 0, bipred=int(kind == 1)))
    good = nal(5, pcm(header()).bytes())
    values = dict(luma_weight=1, luma_offset=0, cb_weight=1, cb_offset=0, cr_weight=1, cr_offset=0)
    values[component] = 128
    w = Bits().ue(0).ue(0).u(1)
    w.se(values["luma_weight"]).se(values["luma_offset"]).u(1)
    for plane in ("cb", "cr"):
        w.se(values[plane+"_weight"]).se(values[plane+"_offset"])
    if kind == 1:
        w.u(0).u(0)  # L1 uses the default weights.
    bad = nal(1, header(kind=kind, idr=False, frame=1, poc=2, weights=w.s).ue(1).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]], params=params)
    assert r.exit_code == 0, r.stderr
    assert "Out of range weight" in r.stderr
    assert "decode_slice_header error" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("fields", [False, True])
def test_explicit_weighted_b_picture_diagnostics(run_cli, tmp_path, spatial, fields):
    stream = sps(frame_only=not fields)+pps()
    b = header(frame_only=not fields)
    for _ in range(2 if fields else 1):
        pcm(b)
    stream += nal(5, b.bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=8,
                            frame_only=not fields).ue(2 if fields else 1).bytes())
    stream += pps(bipred=1)
    for parity in (0, 1) if fields else (None,):
        b = header(kind=1, idr=False, frame=2, poc=4+(parity or 0), ref=0,
                   spatial=spatial, frame_only=not fields, field=parity,
                   weights=weights(1, 2))
        stream += nal(1, b.ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32 if fields else 16)*3,
               ("-debug", "pict", "-loglevel", "debug", "-err_detect", "explode"))
    assert f"weight:1c {'SPAT' if spatial else 'TEMP'}" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr
