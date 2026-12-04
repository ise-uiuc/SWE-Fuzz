"""Registered enhancement metadata survives native H.264 frame allocation."""
import pytest

from test_r1_h264_syntax import flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("fields", [False, True])
def test_registered_lcevc_metadata_before_picture_allocation(run_cli, tmp_path, threads, fields):
    stream = sps(frame_only=not fields)+pps()
    # ITU-T T.35 country UK (0xb4), second country octet, and V-Nova
    # provider (0x5000).
    # The native decoder carries the opaque enhancement payload as side
    # data, while reconstructing the independently specified base picture.
    for frame in range(2):
        stream += sei(4, b"\xb4\x00\x50\x00\x01\x23\x45\x67")
        for parity in (0, 1) if fields else (None,):
            b = header(idr=frame == 0, frame=frame, poc=2*frame+(parity or 0),
                       frame_only=not fields, field=parity)
            stream += nal(5 if frame == 0 else 1, pcm(b).bytes())
    src, dst = tmp_path / "enhancement.264", tmp_path / "base.yuv"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "info", "-threads", str(threads),
                "-thread_type", "frame", "-err_detect", "explode", "-f", "h264",
                "-i", str(src), "-vf", "showinfo", "-fps_mode", "passthrough",
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame(16, 32 if fields else 16)*2
    assert r.stderr.count("side data - LCEVC NAL data:") == 2, r.stderr
