"""User-configured allocation limits reject oversized decoder resources."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r3_h264_packets import matroska


@pytest.mark.parametrize("width,height,threads,message", [
    (256, 128, 1, "Could not allocate memory"),
    (256, 16, 1, "get_buffer() failed"),
    (1024, 1, 1, "Error submitting packet to decoder: Invalid data found when processing input"),
    (2048, 1, 16, "Could not allocate memory"),
    (4096, 1, 16, "Could not allocate memory"),
])
def test_max_alloc_limits_decoder_tables_and_picture(run_cli, tmp_path, width, height, threads, message):
    good = nal(5, pcm(header()).bytes())
    b = header()
    for _ in range(width*height):
        # A complete I16x16 picture, with no residual coefficients.
        b.ue(3).ue(0).se(0)
        cavlc(b, {})
    big = nal(5, b.bytes())
    src = tmp_path / "limited.mkv"
    src.write_bytes(matroska([[good], [sps(width=width, height=height), pps(), big],
                             [sps(), pps(), good]]))
    # These bounds permit the ordinary 16x16 picture. The larger SPS
    # requires a larger non_zero_count table (48 bytes per macroblock),
    # image buffer, or 96-row biprediction scratchpad, respectively.
    r = run_cli("-hide_banner", "-loglevel", "debug", "-max_alloc", "1048576",
                "-threads", str(threads), "-thread_type", "slice", "-err_detect", "explode",
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert message in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
