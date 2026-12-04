"""Startup without random access and incomplete field pictures via ffmpeg."""
import pytest

from test_r1_h264_syntax import header, nal, pcm, pps, sps
from test_r1_h264_syntax import decode, flat_frame
from test_r1_h264_sei import vui
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("option,count", [((), 1), (("-flags2", "+showall"), 4),
                                        (("-flags", "+output_corrupt"), 4)])
def test_predictive_startup_waits_for_idr(run_cli, tmp_path, threads, option, count):
    stream = sps(refs=4)+pps()
    for frame in range(3):
        # A P slice still lacks a recovery point when its MB is I_PCM.
        b = header(kind=0, idr=False, frame=frame, poc=2*frame)
        stream += nal(1, pcm(b, kind=0).bytes())
    stream += nal(5, pcm(header()).bytes())
    src = tmp_path / "startup.264"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-enable_er", "0", "-skip_gray", "0", *option,
                "-f", "h264", "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert f"{count} frames decoded; 0 decode errors" in r.stderr
    assert "Missing reference picture, default is 0" in r.stderr
    if option:
        assert "corrupt decoded frame" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("parity", [0, 1])
@pytest.mark.parametrize("chunks", [False, True])
def test_unpaired_nonreference_fields_enter_delay_queue(run_cli, tmp_path, threads, parity, chunks):
    params = (sps(frame_only=False, refs=4, vui=vui(False, False, reorder=2)), pps())
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    packets = [[good]]
    for frame, field in ((1, parity), (2, parity), (3, parity), (3, parity ^ 1)):
        b = header(idr=False, frame=frame, poc=2*frame+field,
                   frame_only=False, field=field, ref=0)
        packets.append([nal(1, pcm(b).bytes(), ref=0)])
    packets.append([good])
    r = packet_cli(run_cli, tmp_path, packets, params=params, height=32,
                   options=("-threads", str(threads), "-flags2", "+chunks" if chunks else "0"))
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("first_parity", [0, 1])
def test_frame_number_gaps_copy_paired_field_reference(run_cli, tmp_path, threads, first_parity):
    stream = sps(frame_only=False, refs=4)+pps()
    for frame in (0, 3):
        for parity in (first_parity, first_parity ^ 1):
            idr = frame == 0 and parity == first_parity
            b = header(idr=idr, frame=frame, poc=2*frame+parity,
                       frame_only=False, field=parity)
            stream += nal(5 if idr else 1, pcm(b).bytes())
    # A frame-coded picture after the pair copies both progress fields
    # while synthesizing references for the missing frame number four.
    b = header(idr=False, frame=5, poc=10, frame_only=False)
    stream += nal(1, pcm(pcm(b)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*3,
               ("-threads", str(threads), "-loglevel", "debug", "-err_detect", "explode"))
    assert "Frame num gap 3 0" in r.stderr
    assert "Frame num gap 5 3" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr
