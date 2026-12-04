"""Decoder options for metadata-only decoding and frame side-data preference."""
import pytest

from test_r1_h264_syntax import Bits, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei, vui
from test_r3_h264_packets import matroska


@pytest.mark.parametrize("threads,thread_type", [(1, "frame"), (3, "frame"), (3, "slice")])
@pytest.mark.parametrize("chunks", [False, True])
def test_skip_prediction_and_idct_for_null_output(run_cli, tmp_path, threads, thread_type, chunks):
    # Every frame has two independent slices, permitting the slice-thread
    # path to skip pixel work as well as the single-slice path.
    packets = []
    for frame in range(3):
        units = []
        for first in (0, 1):
            b = header(idr=frame == 0, frame=frame, poc=2*frame, first=first)
            units.append(nal(5 if frame == 0 else 1, pcm(b).bytes()))
        packets.append(units)
    src = tmp_path / "skip-pixels.mkv"
    src.write_bytes(matroska(packets, params=(sps(width=2), pps()), width=32))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-thread_type", thread_type, "-skip_pred", "all", "-skip_idct", "all",
                "-err_detect", "0", "-flags2", "+chunks" if chunks else "0",
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("prefer", [False, True])
@pytest.mark.parametrize("interlaced", [False, True])
def test_picture_timing_timecode_side_data_preference(run_cli, tmp_path, prefer, interlaced):
    stream = sps(frame_only=not interlaced, vui=vui(False, False))+pps()
    # Full clock timestamp: 07:06:05:04, ct_type=1 and no time offset.
    b = Bits().u(3, 4)
    for _ in range(2):
        b.u(1).u(1, 2).u(0).u(3, 5).u(1).u(0).u(0).u(4, 8)
        b.u(5, 6).u(6, 6).u(7, 5).u(0, 24)
    stream += sei(1, b.bytes())
    b = header(frame_only=not interlaced)
    for _ in range(2 if interlaced else 1):
        pcm(b)
    stream += nal(5, b.bytes())
    src = tmp_path / "timecode.264"
    src.write_bytes(stream)
    opts = ("-side_data_prefer_packet", "-1") if prefer else ()
    r = run_cli("-hide_banner", "-loglevel", "info", "-threads", "1", *opts,
                "-i", str(src), "-vf", "showinfo", "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    # With no container-supplied replacement, coded SEI is retained even
    # when packet side data is preferred.
    assert "side data - SMPTE 12-1 timecode:" in r.stderr
    assert "timecode - 07:06:05:04, timecode - 07:06:05:04" in r.stderr
