"""Partition bounds, truncated secondary headers, and I16 AC failures."""
import pytest

from test_r1_h264_syntax import Bits, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("structure", ["frame", "field", "mbaff"])
@pytest.mark.parametrize("slice_id", [2, 3])
def test_partition_a_slice_id_bounds(run_cli, tmp_path, structure, slice_id):
    interlaced = structure != "frame"
    params = (sps(width=2, frame_only=not interlaced, mbaff=structure == "mbaff"), pps())
    b = header(frame_only=not interlaced)
    for index in range(4 if interlaced else 2):
        pcm(b, mbaff=structure == "mbaff" and index % 2 == 0)
    good = nal(5, b.bytes())
    a = header(idr=False, frame=1, poc=2, frame_only=not interlaced,
               field=0 if structure == "field" else None).ue(slice_id).ue(25)
    r = packet_cli(run_cli, tmp_path, [[good], [nal(2, a.bytes())], [good]],
                   params=params, width=32, height=32 if interlaced else 16)
    assert r.exit_code == 0, r.stderr
    assert f"slice_id {slice_id} out of range" in r.stderr


@pytest.mark.parametrize("kind", [3, 4])
@pytest.mark.parametrize("redundant", [False, True])
def test_secondary_partition_truncated_header(run_cli, tmp_path, kind, redundant):
    params = (sps(), pps(redundant=redundant))
    good = nal(5, pcm(header(redundant=redundant)).bytes())
    a = header(idr=False, frame=1, poc=2, redundant=redundant).ue(0).ue(25)
    # The RBSP stop bit is excluded from the bit reader. Zeroes therefore
    # have no terminating Exp-Golomb codeword for slice_id / redundant count.
    bad = Bits()
    if redundant:
        bad.ue(0)
    bad.u(0, 32)
    r = packet_cli(run_cli, tmp_path, [[good], [nal(2, a.bytes()), nal(kind, bad.bytes())], [good]],
                   params=params)
    assert r.exit_code == 0, r.stderr
    assert "Truncated slice data partition" in r.stderr


@pytest.mark.parametrize("kind", [3, 4])
def test_secondary_partition_redundant_count_mismatch(run_cli, tmp_path, kind):
    params = (sps(), pps(redundant=True))
    good = nal(5, pcm(header(redundant=True)).bytes())
    a = header(idr=False, frame=1, poc=2, redundant=True).ue(0).ue(25)
    bad = Bits().ue(0).ue(1)
    r = packet_cli(run_cli, tmp_path, [[good], [nal(2, a.bytes()), nal(kind, bad.bytes())], [good]],
                   params=params)
    assert r.exit_code == 0, r.stderr
    assert f"Slice data partition {'B' if kind == 3 else 'C'} does not match the preceding partition A" in r.stderr


@pytest.mark.parametrize("chroma,plane", [(1, 0), (3, 0), (3, 1), (3, 2)])
def test_intra16_ac_invalid_coeff_token(run_cli, tmp_path, chroma, plane):
    params = (sps(chroma=chroma), pps())
    good = nal(5, pcm(header(), chroma=chroma).bytes())
    b = header(idr=False, frame=1, poc=2).ue(15)
    if chroma == 1:
        b.ue(0)
    b.se(0)
    for _ in range(plane):
        cavlc(b, {})
        for _ in range(16):
            cavlc(b, {}, maxcoeff=15)
    cavlc(b, {})  # Valid DC, followed by an invalid first AC coeff_token.
    b.u(0, 40)
    r = packet_cli(run_cli, tmp_path, [[good], [nal(1, b.bytes())], [good]], params=params)
    assert r.exit_code == 0, r.stderr
    assert "corrupted macroblock 0 0 (total_coeff=-1)" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1])
def test_duplicate_short_reference_frame_num(run_cli, tmp_path, threads):
    good = nal(5, pcm(header()).bytes())
    repeated = nal(1, pcm(header(idr=False, frame=0, poc=2)).bytes())
    next_frame = nal(1, pcm(header(idr=False, frame=1, poc=4)).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [repeated], [next_frame], [good]],
                   params=(sps(refs=4), pps()), options=("-threads", str(threads), "-debug", "mmco"))
    assert r.exit_code == 0, r.stderr
    assert "illegal short term buffer state detected" in r.stderr
