"""CAVLC's first level code depends on both total coefficients and trailing ones."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import SCAN4, cavlc
from test_r5_h264_reconstruction import put_sample


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("trailing", [0, 3])
@pytest.mark.parametrize("level", [2, 9, 15, 16, 17, 2200])
def test_cavlc_dense_first_level_and_three_trailing_ones(run_cli, tmp_path, depth, trailing, level):
    # More than ten coefficients starts suffixLength at one unless there
    # are three trailing ones; the latter also suppresses the +2 adjustment.
    values = {i: (-level if i % 2 else level) for i in range(16-trailing)}
    values.update({i: (-1 if i % 2 else 1) for i in range(16-trailing, 16)})
    stream = sps(depth=depth, bypass=True, profile=244)+pps()
    stream += nal(5, pcm(header(), depth=depth).bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, qp_delta=-26-6*(depth-8))
    b.ue(0).ue(0).se(0).se(0).ue(2).se(0)
    cavlc(b, values)
    cavlc(b, {}, nc=16)
    cavlc(b, {}, nc=16)
    cavlc(b, {})
    stream += nal(1, b.bytes())
    expected = bytearray(flat_frame(depth=depth))
    for pos, value in values.items():
        raster = SCAN4[pos]
        # add_pixels4_clear stores a byte or uint16_t in transform bypass.
        sample = ((1 << (depth-1))+value) % (256 if depth == 8 else 65536)
        put_sample(expected, (raster//4)*16+raster % 4, sample, depth)
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""
