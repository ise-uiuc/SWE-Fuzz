"""Dense CAVLC levels and run-before codes, checked with transform bypass."""
import struct

import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc, SCAN4
from test_r2_h264_dense_residual import ZIG8


PATTERNS = [{i: 1 for i in range(16)}, {i: 15 for i in range(16)},
            {i: -2048 for i in range(16)}, {i: 6000 for i in range(16)},
            {0: 2, 15: -1}, {0: 5000, 7: -5000, 15: 1},
            {0: 1, 8: -1, 15: 1}, {0: 2, 1: 2, 2: 2, 15: 2}]


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("block", [4, 8])
@pytest.mark.parametrize("values", PATTERNS)
def test_cavlc_dense_inter_levels_and_runs(run_cli, tmp_path, depth, block, values):
    stream = sps(depth=depth, bypass=True, profile=244) + pps(transform=block == 8)
    stream += nal(5, pcm(header(), depth=depth).bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, qp_delta=-26-6*(depth-8))
    b.ue(0).ue(0).se(0).se(0).ue(2)
    if block == 8:
        b.u(1)
    b.se(0)
    cavlc(b, values)
    cavlc(b, {}, nc=len(values))
    cavlc(b, {}, nc=len(values))
    cavlc(b, {})
    stream += nal(1, b.bytes())
    expected = bytearray(flat_frame(depth=depth))
    size = 1 if depth == 8 else 2
    for pos, level in values.items():
        raster = SCAN4[pos] if block == 4 else ZIG8[4*pos]
        off = (raster//block*16+raster%block)*size
        value = ((1 << (depth-1))+level) % (1 << (8*size))
        expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth)+bytes(expected),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 10), (3, 12)])
@pytest.mark.parametrize("noref_gray", [0, 1])
def test_missing_initial_references_are_neutral(run_cli, tmp_path, chroma, depth, noref_gray):
    stream = sps(chroma=chroma, depth=depth, refs=4) + pps()
    stream += nal(1, header(kind=0, idr=False, frame=4, poc=8).ue(1).bytes())
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)*2,
               ("-flags2", "+showall", "-skip_gray", "0", "-noref_gray", str(noref_gray),
                "-loglevel", "debug"))
    assert "Frame num gap 4 0" in r.stderr
