"""The public truncated-bitstream workaround changes CABAC overread handling."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("bug", ["0", "trunc"])
@pytest.mark.parametrize("keep", [1, 2, 4])
def test_cabac_shortened_skip_picture(run_cli, tmp_path, bug, keep):
    width = height = 8
    b = header()
    for _ in range(width*height):
        pcm(b)
    good = nal(5, b.bytes())
    c = Cabac(0)
    for mb in range(width*height):
        c.bin(11, 1)
        if mb != width*height-1:
            c.terminate(0)
    b = header(kind=0, idr=False, frame=1, poc=2, cabac=True)
    while len(b.s) % 8:
        b.u(1)
    prefix = b.bytes(stop=False)
    payload = cabac_slice(header(kind=0, idr=False, frame=1, poc=2, cabac=True), c)
    bad = nal(1, payload[:len(prefix)+keep])
    r = packet_cli(run_cli, tmp_path, [[good], [pps(cabac=True), bad],
                                      [pps(), good]],
                   params=(sps(width=width, height=height), pps()), width=128, height=128,
                   options=("-bug", bug))
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr, r.stderr
    if keep == 1 and bug == "0":
        assert "bytestream overread -4" in r.stderr
    else:
        assert "bytestream overread" not in r.stderr
