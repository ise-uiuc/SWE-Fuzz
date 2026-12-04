"""Disallowed frame-number gaps, stale dummy references, and caller cropping."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r3_h264_packets import matroska


def no_gap_sps(refs=4):
    b = Bits().u(66, 8).u(0, 8).u(30, 8).ue(0)
    b.ue(0).ue(2).ue(refs).u(0).ue(0).ue(0).u(1).u(1).u(0).u(0)
    return nal(7, b.bytes())


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("allow", [False, True])
def test_stale_gap_references_removed_after_nonreference_frames(run_cli, tmp_path, threads, allow):
    stream = (sps(poc_type=2, refs=4) if allow else no_gap_sps())+pps()
    stream += nal(5, pcm(header(poc_type=2)).bytes())
    for frame in range(4, 11):
        ref = 3 if frame == 10 else 0
        b = header(idr=False, frame=frame, poc_type=2, ref=ref)
        stream += nal(1, pcm(b).bytes(), ref=ref)
    stream += nal(1, header(kind=0, idr=False, frame=11, poc_type=2, override=4).ue(1).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*9,
               ("-threads", str(threads), "-debug", "mmco", "-loglevel", "debug"))
    assert "Frame num gap 4 0" in r.stderr
    assert "9 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("width,height", [(31, 31), (32, 31), (31, 32), (33, 32), (32, 33), (16, 16)])
@pytest.mark.parametrize("crop", [None, (1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 1)])
def test_container_dimensions_and_sps_crop_agree(run_cli, tmp_path, width, height, crop):
    b = header()
    for _ in range(4):
        pcm(b, chroma=3)
    src, dst = tmp_path / "dimensions.mkv", tmp_path / "dimensions.yuv"
    src.write_bytes(matroska([[nal(5, b.bytes())]], width=width, height=height,
                            params=(sps(width=2, height=2, chroma=3, crop=crop), pps())))
    sw = 32-((crop[0]+crop[1]) if crop else 0)
    sh = 32-((crop[2]+crop[3]) if crop else 0)
    use_caller = (not crop or not crop[0] and not crop[2]) and 16 < width <= sw and 16 < height <= sh
    ow, oh = (width, height) if use_caller else (sw, sh)
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "1", "-i", str(src),
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame(ow, oh, 3)
