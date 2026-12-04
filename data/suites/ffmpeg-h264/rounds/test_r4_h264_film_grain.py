"""Film-grain picture buffers and abbreviated SEI clock timestamps. Round four."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei


def grain(model):
    # H.264 D.1.19: no component models means each output plane is copied.
    b = Bits().u(0).u(model, 2).u(0).u(0, 2).u(2, 4).u(0, 3).ue(1)
    return sei(19, b.bytes())


@pytest.mark.parametrize("threads,depth,model,export", [
    (t, d, m, e) for t in (1, 3) for d in (8, 10) for m in (0, 1) for e in (False, True)
    if e or t == 1 or (d == 8 and m == 0)
])
def test_film_grain_reference_and_output_buffers(run_cli, tmp_path, threads, depth, model, export):
    stream = sps(depth=depth)+pps()+grain(model)
    stream += nal(5, pcm(header(), depth=depth).bytes())
    stream += grain(model)+nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += grain(model)+nal(1, header(kind=1, idr=False, frame=2, poc=2,
                                        ref=0, spatial=False).ue(1).bytes(), ref=0)
    stream += grain(model)+nal(1, header(kind=0, idr=False, frame=2, poc=6).ue(1).bytes())
    # A cancel message before the next IDR restores ordinary picture buffers.
    stream += sei(19, Bits().u(1).bytes())+nal(5, pcm(header(), depth=depth).bytes())
    options = ("-threads", str(threads), "-thread_type", "frame", "-loglevel", "warning")
    if export:
        options += ("-export_side_data", "+film_grain")
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)*5, options)
    if not export and (model != 0 or depth != 8):
        assert "Failed synthesizing film grain, ignoring: Not yet implemented in FFmpeg, patches welcome" in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("counting", [0, 1, 2, 6, 7])
@pytest.mark.parametrize("dropped", [False, True])
def test_clock_without_seconds_or_time_offset(run_cli, tmp_path, counting, dropped):
    # Minimal VUI with one NAL HRD schedule and time_offset_length=0.
    v = Bits().u(0, 4).u(1).u(1, 32).u(50, 32).u(1).u(1)
    v.ue(0).u(0, 8).ue(10).ue(20).u(1).u(4, 5).u(4, 5).u(4, 5).u(0, 5)
    v.u(0).u(0).u(1).u(0)
    b = Bits().u(2, 5).u(0, 5).u(0, 4).u(1).u(1, 2).u(0).u(counting, 5)
    b.u(0).u(0).u(dropped).u(4, 8).u(0)  # seconds_flag=0; no time_offset bits
    stream = sps(vui=v.s)+pps()+sei(1, b.bytes())+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(),
               ("-loglevel", "debug", "-err_detect", "explode"))
    assert "ct_type:2 pic_struct:0" in r.stderr
