"""VUI truncation and macroblock QP wrapping, with recovery checked in pixels."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc, COEFF_TOKEN_BITS, COEFF_TOKEN_LEN, TOTAL_ZEROS_BITS, TOTAL_ZEROS_LEN, RUN_BITS, RUN_LEN
from test_r1_h264_sei import vui


@pytest.mark.parametrize("nal_hrd", [False, True])
def test_hrd_cpb_count_exceeds_thirty_two(run_cli, tmp_path, nal_hrd):
    b = Bits().u(0, 4).u(0).u(nal_hrd)
    if not nal_hrd:
        b.u(1)
    # 35 is beyond the syntax limit 31. The decoder's nine-bit Golomb
    # lookup returns its invalid sentinel 32, making cpb_count=33.
    b.ue(35)
    stream = sps(vui=b.s)+sps()+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert "cpb_count 33 invalid" in r.stderr


@pytest.mark.parametrize("timing", [False, True])
def test_vui_ends_before_bitstream_restrictions(run_cli, tmp_path, timing):
    # Aspect, overscan, video signal and chroma location absent. A timing
    # flag without the following 64-bit clock fields is handled tolerantly.
    vui = Bits().u(0, 4).u(1).s if timing else Bits().u(0, 7).u(1).s
    stream = sps(vui=vui)+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug", "-debug", "pict"))
    assert "Truncated VUI (1)" in r.stderr if timing else "reo:-1" in r.stderr


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("delta", [-150, -53, -27, 26, 52, 53, 150])
def test_cavlc_macroblock_qp_wrap_and_rejection(run_cli, tmp_path, depth, delta):
    stream = sps(depth=depth)+pps()+nal(5, pcm(header(), depth=depth).bytes())
    b = header(idr=False, frame=1, poc=2).ue(3).ue(0).se(delta)
    cavlc(b, {})
    stream += nal(1, b.bytes())+nal(9, b"\xf0", ref=0)
    stream += nal(5, pcm(header(), depth=depth).bytes())
    limit = 51+6*(depth-8)
    qp = 26+6*(depth-8)+delta
    if qp < 0:
        qp += limit+1
    elif qp > limit:
        qp -= limit+1
    valid = 0 <= qp <= limit
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)*(3 if valid else 2),
               ("-err_detect", "explode"))
    assert r.stderr == "" if valid else f"dquant out of range ({delta}) at 0 0" in r.stderr


@pytest.mark.parametrize("depth", [8, 10])
def test_cavlc_run_before_exceeds_remaining_zeros(run_cli, tmp_path, depth):
    stream = sps(depth=depth)+pps()+nal(5, pcm(header(), depth=depth).bytes())
    b = header(idr=False, frame=1, poc=2).ue(3).ue(0).se(0)
    # Two trailing ones and seven total zeros; the large run_before table
    # contains run=14, which is syntactically decodable but inconsistent.
    b.u(COEFF_TOKEN_BITS[0][10], COEFF_TOKEN_LEN[0][10]).u(0, 2)
    b.u(TOTAL_ZEROS_BITS[1][7], TOTAL_ZEROS_LEN[1][7])
    b.u(RUN_BITS[6][14], RUN_LEN[6][14])
    stream += nal(1, b.bytes())+nal(9, b"\xf0", ref=0)
    stream += nal(5, pcm(header(), depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)*2, ("-err_detect", "explode"))
    assert "negative number of zero coeffs at 0 0" in r.stderr


def test_sps_macroblock_height_integer_overflow(run_cli, tmp_path):
    stream = sps(height=1 << 30)+sps()+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert "height overflow" in r.stderr


@pytest.mark.parametrize("build", [1, 43, 44, 160])
@pytest.mark.parametrize("reorder", [0, 2])
def test_timing_info_old_encoder_compatibility(run_cli, tmp_path, build, reorder):
    stream = sps(vui=vui(False, False, reorder=reorder))+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(),
               ("-x264_build", str(build), "-debug", "pict", "-loglevel", "debug"))
    assert f"b8 reo:{reorder}" in r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr
