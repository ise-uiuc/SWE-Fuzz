"""AVC sequence headers in FLV become packet-side decoder configuration."""
import pytest

from test_r1_h264_syntax import flat_frame, header, nal, pcm, pps, sps
from test_r3_h264_packets import avcc


def flv_tag(payload, timestamp):
    tag = (b"\x09"+len(payload).to_bytes(3, "big")+
           (timestamp & 0xffffff).to_bytes(3, "big")+
           bytes([timestamp >> 24])+b"\0\0\0"+payload)
    return tag+(len(tag)).to_bytes(4, "big")


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("length_size", [1, 2, 4])
@pytest.mark.parametrize("change", ["refs", "dimensions", "depth"])
def test_flv_avc_sequence_header_changes(run_cli, tmp_path, threads, length_size, change):
    data = b"FLV\x01\x01\0\0\0\x09\0\0\0\0"
    for index in range(3):
        width = 2 if index == 1 and change == "dimensions" else 1
        depth = 10 if index == 1 and change == "depth" else 8
        params = (sps(width=width, depth=depth, refs=3 if index == 1 else 2), pps())
        nls = length_size if index == 1 else 4
        data += flv_tag(b"\x17\0\0\0\0"+avcc(params, nls), 40*index)
        b = header()
        for _ in range(width):
            pcm(b, depth=depth)
        unit = nal(5, b.bytes())[4:]
        # A one-byte length uses a compact I4x4 picture instead of PCM.
        if nls == 1:
            b = header()
            for _ in range(width):
                b.ue(0)
                b.s += "1"*16
                b.ue(0).ue(3)
            unit = nal(5, b.bytes())[4:]
        data += flv_tag(b"\x17\x01\0\0\0"+len(unit).to_bytes(nls, "big")+unit, 40*index)
    data += flv_tag(b"\x17\x02\0\0\0", 120)
    src, dst = tmp_path / "config.flv", tmp_path / "decoded.yuv"
    src.write_bytes(data)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-err_detect", "explode", "-i", str(src), "-fps_mode", "passthrough",
                "-pix_fmt", "yuv420p", "-s", "16x16", "-c:v", "rawvideo",
                "-threads", "1", "-f", "rawvideo", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame()*3, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr
