"""Deliberate packet-level slice errors with independent IDR recovery."""
import pytest

from test_r1_h264_syntax import Bits, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice, i_flat
from test_r3_h264_packets import matroska, packet_cli


@pytest.mark.parametrize("threads", [1, 3])
def test_idr_and_nonidr_slices_mixed_in_frame(run_cli, tmp_path, threads):
    good = nal(5, pcm(pcm(header())).bytes())
    bad = [nal(5, pcm(header()).bytes()),
           nal(1, pcm(header(idr=False, first=1)).bytes())]
    r = packet_cli(run_cli, tmp_path, [[good], bad, [good]],
                   params=(sps(width=2), pps()), width=32,
                   options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert "Invalid mix of IDR and non-IDR slices" in r.stderr


@pytest.mark.parametrize("cabac", [False, True])
@pytest.mark.parametrize("threads", [2, 3])
def test_overlapping_slices_rejected_before_next_macroblock(run_cli, tmp_path, cabac, threads):
    params = (sps(width=2), pps(cabac=cabac))
    if cabac:
        c = Cabac()
        i_flat(c, "i4")
        c.terminate(0)
        # The first slice explicitly continues into the second slice's MB.
        # Zero neighbors have the same I4x4 contexts as the first MB.
        i_flat(c, "i4")
        first = nal(5, cabac_slice(header(), c))
        c = Cabac()
        i_flat(c, "i4")
        second = nal(5, cabac_slice(header(first=1), c))
    else:
        first = nal(5, pcm(pcm(header())).bytes())
        second = nal(5, pcm(header(first=1)).bytes())
    r = packet_cli(run_cli, tmp_path, [[first, second], [first]], params=params, width=32,
                   options=("-threads", str(threads), "-thread_type", "slice"))
    assert r.exit_code == 0, r.stderr
    assert "Slice overlaps with next at 1" in r.stderr


@pytest.mark.parametrize("slice_type", [5, 7, 9, 10])
def test_frame_thread_lookahead_slice_type_codes(run_cli, tmp_path, slice_type):
    good = nal(5, pcm(header()).bytes())
    b = Bits().ue(0).ue(slice_type).ue(0).u(1, 4).u(2, 4)
    if slice_type in (5,):
        b.u(0).u(0)
    b.u(0).se(0)
    if slice_type == 9:
        b.se(0)
    b.ue(1)
    if slice_type == 5:
        b.ue(1)
    elif slice_type == 7:
        pcm(b)
    elif slice_type == 9:
        # SI macroblock codes have the extra SI type before the I types.
        b.ue(26).align()
        b.s += "10000000"*384
    r = packet_cli(run_cli, tmp_path, [[good], [nal(1, b.bytes())], [good]],
                   options=("-threads", "3", "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    assert ("slice type 10 too large" if slice_type == 10 else "3 frames decoded; 0 decode errors") in r.stderr


def test_slice_counter_sentinel_limit(run_cli, tmp_path):
    # Repeated first_mb=1 is legal to parse even though it replaces the same
    # macroblock. Slice numbers 0xfffe and 0xffff are reserved by slice_table.
    def intra(first):
        b = header(first=first).ue(0)
        b.s += "1"*16
        return nal(5, b.ue(0).ue(3).bytes())
    packet = [intra(0)]+[intra(1)]*65534
    good = nal(5, pcm(pcm(header())).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], packet, [good]],
                   params=(sps(width=2), pps()), width=32)
    assert r.exit_code == 0, r.stderr
    assert "Too many slices (65535)" in r.stderr
    assert "Possibly too many slices (32 >= 32)" in r.stderr


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("aggressive", [False, True])
def test_cavlc_trailing_data_recognition(run_cli, tmp_path, partial, aggressive):
    params = (sps(width=2), pps())
    good = nal(5, pcm(pcm(header())).bytes())
    b = pcm(header(idr=False, frame=1, poc=2))
    if not partial:
        pcm(b)
    # Extra nonzero bits cannot be interpreted as RBSP trailing padding.
    b.u(0, 16)
    src = tmp_path / "trailing.mkv"
    src.write_bytes(matroska([[good], [nal(1, b.bytes())], [good]], params=params, width=32))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1", "-err_detect",
                "aggressive+explode" if aggressive else "explode", "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert ("error while decoding MB 1 0" if partial else
            "2 frames decoded; 1 decode errors" if aggressive else "3 frames decoded; 0 decode errors") in r.stderr


@pytest.mark.parametrize("first_parity", [0, 1])
@pytest.mark.parametrize("split", [False, True])
def test_slice_thread_pending_fields_in_one_packet(run_cli, tmp_path, first_parity, split):
    params = (sps(width=3, height=2, frame_only=False), pps())
    b = header(frame_only=False, deblock=0)
    for _ in range(12):
        pcm(b)
    good = nal(5, b.bytes())
    pair = []
    for parity in (first_parity, first_parity ^ 1):
        for first in (0, 3) if split else (0,):
            b = header(idr=False, frame=1, poc=2+parity, frame_only=False,
                       field=parity, first=first, deblock=0)
            for _ in range(3 if split else 6):
                pcm(b)
            pair.append(nal(1, b.bytes()))
    src, dst = tmp_path / "paired.mkv", tmp_path / "paired.yuv"
    src.write_bytes(matroska([[good], pair], params=params, width=48, height=64))
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "3", "-thread_type", "slice",
                "-enable_er", "0", "-err_detect", "explode", "-i", str(src), "-fps_mode", "passthrough",
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", str(dst))
    assert r.exit_code == 0, r.stderr
    assert dst.read_bytes() == flat_frame(48, 64)*2, r.stderr
    assert r.stderr == ""


