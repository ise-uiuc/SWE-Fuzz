"""Reference selection and SPS changes after the decoder has started."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import vui
from test_r3_h264_packets import matroska


@pytest.mark.parametrize("bipred", [0, 2])
@pytest.mark.parametrize("spatial", [False, True])
def test_long_term_reference_with_distinct_poc(run_cli, tmp_path, bipred, spatial):
    stream = sps(refs=3) + pps(bipred=bipred)
    stream += nal(5, pcm(header(long_idr=True)).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=8).ue(1).bytes())
    # B header: L0 explicitly selects long_term_pic_num 0; L1 selects
    # short-term frame 1. Their POCs differ, so the long-term scaling rule
    # applies independently of the zero-distance special case.
    b = Bits().ue(0).ue(1).ue(0).u(2, 4).u(2, 4).u(spatial).u(0)
    b.u(1).ue(2).ue(0).ue(3)
    b.u(1).ue(0).ue(0).ue(3)
    b.se(0).ue(1).ue(1)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("threads", [1, 3])
def test_inband_sps_increases_reorder_delay(run_cli, tmp_path, threads):
    initial = sps(vui=vui(False, False, reorder=0))
    updated = sps(vui=vui(False, False, reorder=2))
    packets = [[nal(5, pcm(header()).bytes())],
               [updated, pps(), nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())],
               [nal(1, pcm(header(idr=False, frame=2, poc=4, ref=0)).bytes(), ref=0)]]
    src = tmp_path / "reorder.mkv"
    dst = tmp_path / "decoded.yuv"
    src.write_bytes(matroska(packets, params=(initial, pps())))
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", str(threads),
                "-err_detect", "explode", "-i", str(src), "-fps_mode", "passthrough",
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", str(dst))
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert dst.read_bytes() == flat_frame()*3
