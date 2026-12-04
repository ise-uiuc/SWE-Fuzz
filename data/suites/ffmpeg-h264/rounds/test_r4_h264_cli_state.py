"""Container initialization and decoder state options through ffmpeg. Round four."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import vui
from test_r3_h264_packets import avcc, matroska


@pytest.mark.parametrize("threads", [1, 3])
def test_smv2_reference_count_compatibility_tag(run_cli, tmp_path, threads):
    stream = sps(refs=0)+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(),
               ("-tag:v", "SMV2", "-threads", str(threads), "-debug", "pict", "-loglevel", "debug"))
    assert "poc:0 ref:2 1x1" in r.stderr


@pytest.mark.parametrize("enabled", [0, 1])
def test_explicit_error_resilience_with_slice_threads(run_cli, tmp_path, enabled):
    stream = sps(width=2, height=2)+pps()
    for first in (0, 2):
        b = header(first=first, deblock=0)
        pcm(b)
        pcm(b)
        stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32),
               ("-threads", "3", "-thread_type", "slice", "-enable_er", str(enabled), "-loglevel", "warning"))
    if enabled:
        assert "Error resilience with slice threads is enabled" in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("explode", [False, True])
def test_bad_container_extradata_with_inband_parameter_sets(run_cli, tmp_path, explode):
    src = tmp_path / "bad-private.mkv"
    good = nal(5, pcm(header()).bytes())
    data = matroska([[sps(), pps(), good]])
    private = avcc((sps(), pps()))
    invalid = bytearray(private)
    invalid[6:8] = b"\xff\xff"  # SPS length exceeds the whole configuration record.
    src.write_bytes(data.replace(private, bytes(invalid)))
    opts = ("-err_detect", "explode") if explode else ()
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1", "-nal_length_size", "4", *opts,
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == (183 if explode else 0), r.stderr
    assert "Error decoding the extradata" in r.stderr
    if not explode:
        assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_container_reorder_limit_initializes_frame_delay(run_cli, tmp_path, threads):
    src = tmp_path / "reorder.mkv"
    src.write_bytes(matroska([[nal(5, pcm(header()).bytes())]],
                            params=(sps(vui=vui(False, False, reorder=2)), pps())))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("replace_long", [False, True])
def test_repeated_short_to_long_marking(run_cli, tmp_path, replace_long):
    stream = sps(refs=4)+pps()+nal(5, pcm(header()).bytes())
    marking = Bits().ue(3).ue(0).ue(1)
    if replace_long:
        marking.ue(6).ue(1)
    marking.ue(0)
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2, marking=marking.s)).bytes())
    marking = Bits().ue(3).ue(1).ue(1).ue(0)
    stream += nal(1, pcm(header(idr=False, frame=2, poc=4, marking=marking.s)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*3, ("-debug", "mmco", "-loglevel", "debug"))
    assert "mmco:3 0 1" in r.stderr
    if replace_long:
        assert "mmco: unref short failure" in r.stderr
    else:
        assert "mmco: unref short failure" not in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("reorder", [0, 2])
def test_looping_container_flushes_decoder_references(run_cli, tmp_path, threads, reorder):
    src, dst = tmp_path / "loop.mkv", tmp_path / "loop.yuv"
    packets = [[nal(5, pcm(header()).bytes())],
               [nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())]]
    src.write_bytes(matroska(packets, params=(sps(vui=vui(False, False, reorder=reorder)), pps())))
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", str(threads),
                "-stream_loop", "1", "-i", str(src), "-map", "0:v:0", "-fps_mode", "passthrough",
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "-y", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame()*4
