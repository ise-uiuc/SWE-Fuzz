import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("options", [(), ("-flags2", "+chunks"), ("-flags", "+low_delay")])
def test_parameter_set_changes_reinitialize_decoder(run_cli, tmp_path, threads, options):
    formats = [(1, 1, 1, 8), (2, 2, 1, 8), (2, 1, 2, 10),
               (1, 2, 3, 12), (1, 1, 0, 8), (1, 1, 1, 8)]
    stream = b""
    for width, height, chroma, depth in formats:
        stream += sps(width=width, height=height, chroma=chroma, depth=depth) + pps()
        b = header()
        for _ in range(width*height):
            pcm(b, chroma=chroma, depth=depth)
        stream += nal(5, b.bytes())
    src, dst = tmp_path / "changes.h264", tmp_path / "normalized.yuv"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", str(threads), *options,
                "-f", "h264", "-i", str(src), "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
                "-s", "16x16", "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "-y", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame()*len(formats), r.stderr


@pytest.mark.parametrize("preferred,name", [(16, "smpte2084"), (18, "arib-std-b67"), (13, "iec61966-2-1")])
def test_alternative_transfer_characteristics(run_cli, tmp_path, preferred, name):
    stream = sps() + pps() + sei(147, bytes([preferred])) + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "info"))
    assert name in r.stderr


@pytest.mark.parametrize("op,value,message,explode", [(0, 16, "abs_diff_pic_num overflow", True),
                                                     (1, 16, "abs_diff_pic_num overflow", True),
                                                     (2, 32, "long_term_pic_idx overflow", True)] +
    [(op, value, "reference picture missing during reorder", explode)
     for op, value in ((0, 4), (2, 3)) for explode in (False, True)])
@pytest.mark.parametrize("kind", [0, 1])
def test_reference_reorder_errors_and_fallback(run_cli, tmp_path, op, value, message, kind, explode):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=4)).bytes())
    reorder = Bits().ue(op).ue(value).ue(3).s
    b = header(kind=kind, idr=False, frame=2, poc=2, ref=0, reorder=reorder)
    stream += nal(1, b.ue(1).bytes(), ref=0)
    stream += nal(5, pcm(header()).bytes())
    fallback = not explode and "missing during reorder" in message
    r = decode(run_cli, tmp_path, stream, flat_frame()*(4 if fallback else 3),
               ("-err_detect", "explode") if explode else ())
    assert message in r.stderr


@pytest.mark.parametrize("marking,long_idr,message", [
    (Bits().ue(1).ue(7).ue(0).s, False, "mmco: unref short failure"),
    (Bits().ue(2).ue(7).ue(0).s, False, "mmco: unref long failure"),
    (Bits().ue(6).ue(1).ue(6).ue(2).ue(0).s, False, "mmco: cannot assign current picture to 2 long term references"),
])
def test_mmco_invalid_operations(run_cli, tmp_path, marking, long_idr, message):
    stream = sps(refs=4) + pps() + nal(5, pcm(header(long_idr=long_idr)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2, marking=marking)).bytes())
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*3, ("-debug", "mmco", "-loglevel", "debug"))
    assert message in r.stderr
