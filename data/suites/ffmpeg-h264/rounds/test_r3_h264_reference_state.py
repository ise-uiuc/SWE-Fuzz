"""Reference marking limits and complementary field transitions."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("long_refs", [False, True])
@pytest.mark.parametrize("threads", [1, 3])
def test_explicit_marking_exceeds_dpb_limit(run_cli, tmp_path, long_refs, threads):
    stream = sps(refs=1) + pps() + nal(5, pcm(header(long_idr=long_refs)).bytes())
    for frame in (1, 2):
        marking = Bits()
        if long_refs:
            marking.ue(6).ue(frame)
        marking.ue(0)
        stream += nal(1, pcm(header(idr=False, frame=frame, poc=2*frame, marking=marking.s)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-threads", str(threads), "-debug", "mmco", "-loglevel", "debug"))
    assert ("number of reference frames (2+0) exceeds max (1; probably corrupt input), discarding one"
            if long_refs else "number of reference frames (0+2) exceeds max (1; probably corrupt input), discarding one") in r.stderr


@pytest.mark.parametrize("first_long", [False, True])
def test_complementary_fields_disagree_on_reference_kind(run_cli, tmp_path, first_long):
    stream = sps(frame_only=False, refs=4) + pps()
    stream += nal(5, pcm(header(frame_only=False, field=0, long_idr=first_long)).bytes())
    marking = None if first_long else Bits().ue(6).ue(0).ue(0).s
    stream += nal(1, pcm(header(idr=False, frame_only=False, field=1, poc=1, marking=marking)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32), ("-debug", "mmco", "-loglevel", "debug"))
    assert ("illegal short term reference assignment for second field in complementary field pair (first field is long term)"
            if first_long else "mmco: cannot assign current picture to short and long at the same time") in r.stderr


@pytest.mark.parametrize("opcode,arg", [(2, 16), (2, 31), (3, 16), (4, 17), (6, 16)])
def test_field_mmco_long_reference_bounds(run_cli, tmp_path, opcode, arg):
    stream = sps(frame_only=False, refs=4) + pps()
    for field in (0, 1):
        stream += nal(5 if field == 0 else 1, pcm(header(idr=field == 0, frame_only=False, field=field, poc=field)).bytes())
    marking = Bits().ue(opcode)
    if opcode == 3:
        marking.ue(0)
    marking.ue(arg).ue(0)
    stream += nal(1, pcm(header(idr=False, frame=1, frame_only=False, field=0, poc=2, marking=marking.s)).bytes())
    src = tmp_path / "mmco.h264"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-debug", "mmco", "-threads", "1",
                "-f", "h264", "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert ("mmco: unref long failure" if opcode == 2 else
            f"illegal long ref in memory management control operation {opcode}") in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_reference_and_nonreference_complementary_fields(run_cli, tmp_path, threads):
    params = (sps(frame_only=False), pps())
    good = header(frame_only=False)
    pcm(good)
    pcm(good)
    top = nal(1, pcm(header(idr=False, frame=1, poc=2, frame_only=False, field=0)).bytes())
    bottom = nal(1, pcm(header(idr=False, frame=1, poc=3, frame_only=False, field=1, ref=0)).bytes(), ref=0)
    r = packet_cli(run_cli, tmp_path, [[nal(5, good.bytes())], [top, bottom], [nal(5, good.bytes())]],
                   params=params, height=32, options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert "Found reference and non-reference fields in the same frame" in r.stderr
