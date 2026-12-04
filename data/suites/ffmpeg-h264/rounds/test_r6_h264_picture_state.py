"""Frame-number wrap, dummy field refs and changing recovery deadlines."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("refs", [1, 2])
@pytest.mark.parametrize("threads", [1, 3])
def test_frame_number_gaps_shorten_across_modulo_wrap(run_cli, tmp_path, refs, threads):
    stream = sps(poc_type=2, refs=refs) + pps()
    for index, frame in enumerate((0, 14, 1, 14, 0)):
        b = header(idr=index == 0, frame=frame, poc_type=2)
        stream += nal(5 if index == 0 else 1, pcm(b).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*5,
               ("-threads", str(threads), "-loglevel", "debug"))
    assert f"Frame num gap 1 {16-refs}" in r.stderr
    assert "5 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("first_parity", [0, 1])
def test_gap_dummy_frame_copies_completed_field_reference(run_cli, tmp_path, threads, first_parity):
    stream = sps(frame_only=False, refs=4) + pps()
    for parity in (first_parity, first_parity ^ 1):
        b = header(idr=parity == first_parity, frame_only=False,
                   field=parity, poc=parity)
        stream += nal(5 if parity == first_parity else 1, pcm(b).bytes())
    b = header(kind=0, idr=False, frame=4, poc=8, frame_only=False).ue(2)
    stream += nal(1, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*2,
               ("-threads", str(threads), "-loglevel", "debug"))
    assert "Frame num gap 4 0" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("counts", [(4, 1, 3, 0), (1, 4, 0, 1), (0, 0, 0, 0)])
def test_later_recovery_sei_updates_existing_deadline(run_cli, tmp_path, threads, counts):
    stream = sps(refs=4) + pps()
    for frame, count in enumerate(counts):
        stream += sei(6, Bits().ue(count).u(1).u(0).u(0, 2).bytes())
        stream += nal(1, pcm(header(idr=False, frame=frame, poc=2*frame)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*4,
               ("-threads", str(threads), "-flags2", "+showall", "-loglevel", "debug"))
    assert "4 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("tail", ["nonidr", "idr"])
def test_third_picture_start_in_frame_thread_packet(run_cli, tmp_path, tail):
    params = (sps(frame_only=False), pps())
    b = pcm(pcm(header(frame_only=False)))
    good = nal(5, b.bytes())
    packet = []
    for parity in (0, 1):
        b = header(idr=False, frame=1, poc=2+parity, frame_only=False, field=parity)
        packet.append(nal(1, pcm(b).bytes()))
    b = header(idr=tail == "idr", frame=1, poc=4, frame_only=False, field=0)
    packet.append(nal(5 if tail == "idr" else 1, pcm(b).bytes()))
    r = packet_cli(run_cli, tmp_path, [[good], packet, [good]], params=params, height=32,
                   options=("-threads", "3", "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    # The complementary pair has already ended. Another first_mb=0
    # field in this packet cannot be attached to that completed picture.
    assert "decode_slice_header error" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
