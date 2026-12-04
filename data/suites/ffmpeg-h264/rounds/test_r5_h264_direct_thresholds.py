"""Direct prediction's component-wise col_zero thresholds and equal-POC refs."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r2_h264_direct import direct_stream


@pytest.mark.parametrize("coltype", ["p16", "p16x8", "p8x16", "p8", "b_l1", "b8_l1"])
@pytest.mark.parametrize("spatial,inference", [(True, False), (True, True), (False, True)])
@pytest.mark.parametrize("mv", [(0, 2), (2, 0), (1, -2), (-2, 1)])
def test_colocated_motion_one_component_exceeds_one(run_cli, tmp_path, coltype, spatial, inference, mv):
    stream, _, count = direct_stream(coltype, spatial, inference, colmv=mv)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48)*count,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("colmode,curmode", [("frame", "field"), ("field", "frame"), ("mixed", "mixed")])
@pytest.mark.parametrize("coltype", ["p16", "p8", "b_l1", "b8_l1"])
@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("mv", [(0, 2), (2, 0)])
def test_mbaff_col_zero_component_thresholds(run_cli, tmp_path, colmode, curmode, coltype, spatial, mv):
    stream, _, count = direct_stream(coltype, spatial, colmode=colmode, curmode=curmode, colmv=mv)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96)*count,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("long_refs", [False, True])
@pytest.mark.parametrize("poc", [0, 1, 7])
@pytest.mark.parametrize("fields", [False, True])
def test_implicit_weight_and_temporal_scale_equal_reference_poc(run_cli, tmp_path, long_refs, poc, fields):
    stream = sps(refs=4, frame_only=not fields)+pps(refs=2, bipred=2)
    for frame in (0, 1):
        b = header(idr=frame == 0, frame=frame, poc=0, frame_only=not fields,
                   long_idr=long_refs,
                   marking=Bits().ue(6).ue(1).ue(0).s if long_refs and frame else None)
        for _ in range(2 if fields else 1):
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    for parity in (0, 1) if fields else (None,):
        b = header(kind=1, idr=False, frame=2, poc=poc+(parity or 0),
                   frame_only=not fields, field=parity, ref=0, spatial=False)
        b.ue(1)
        stream += nal(1, b.bytes(), ref=0)
    if not fields and not long_refs:
        src = tmp_path / "equal-poc.h264"
        src.write_bytes(stream)
        r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "3", "-err_detect", "explode",
                    "-f", "h264", "-i", str(src), "-f", "null", "-")
        assert r.exit_code == 0, r.stderr
        # With equal POCs the short-term sorted list has one entry. Requiring
        # two entries in this malformed B slice must fail the final list check.
        assert "Missing reference picture" in r.stderr
        assert "decode_slice_header error" in r.stderr
        return
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32 if fields else 16)*3,
               ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert r.stderr == ""
