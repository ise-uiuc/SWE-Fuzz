"""Less frequent H.264 slice and parameter syntax through the CLI."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("cabac", [False, True])
@pytest.mark.parametrize("deblock", [False, True])
def test_switching_p_slice_skip(run_cli, tmp_path, cabac, deblock):
    # PCM anchor uses CAVLC; replace PPS before decoding the SP slice.
    stream = sps()+pps(deblock=deblock)
    stream += nal(5, pcm(header(deblock=1 if deblock else None)).bytes())
    stream += pps(cabac=cabac, deblock=deblock)
    b = header(kind=3, idr=False, frame=1, poc=2, cabac=cabac,
               deblock=1 if deblock else None)
    if cabac:
        from test_r1_h264_cabac import Cabac, cabac_slice
        payload = cabac_slice(b, Cabac(0).bin(11, 1))
    else:
        payload = b.ue(1).bytes()
    stream += nal(1, payload)
    r = decode(run_cli, tmp_path, stream, flat_frame()*2, ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("poc_type", [0, 1])
@pytest.mark.parametrize("fields", [False, True])
def test_picture_order_present_in_field_and_frame_slices(run_cli, tmp_path, poc_type, fields):
    stream = sps(poc_type=poc_type, frame_only=False)+pps(order=True)
    for parity in (0, 1) if fields else (None,):
        b = header(poc_type=poc_type, frame_only=False, field=parity,
                   poc=parity or 0, order=True)
        for _ in range(1 if fields else 2):
            pcm(b)
        stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("layout,label", [("frame", "FRM"), ("field", "PIC-AFF"),
                                         ("mbaff", "MB-AFF")])
def test_parameter_picture_layout_diagnostics(run_cli, tmp_path, layout, label):
    aff = layout == "mbaff"
    stream = sps(frame_only=layout == "frame", mbaff=aff)+pps()
    b = header(frame_only=layout == "frame")
    if aff:
        b.u(0)
    for _ in range(1 if layout == "frame" else 2):
        pcm(b)
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream,
               flat_frame(16, 16 if layout == "frame" else 32),
               ("-debug", "pict", "-loglevel", "debug"))
    assert f"{label} 8B8 crop:0/0/0/0  420" in r.stderr


def test_unknown_level_keeps_default_dpb_bound(run_cli, tmp_path):
    unit = bytearray(sps())
    unit[7] = 99  # level_idc follows profile_idc and constraint flags.
    r = decode(run_cli, tmp_path, bytes(unit)+pps()+nal(5, pcm(header()).bytes()),
               flat_frame(), ("-debug", "pict", "-loglevel", "debug"))
    assert "profile:100/99" in r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


def test_pps_list_one_reference_overflow(run_cli, tmp_path):
    # num_ref_idx_l0_default_active_minus1=0 is valid; only L1 exceeds 31.
    b = Bits().ue(0).ue(0).u(0).u(0).ue(0).ue(0).ue(32)
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [nal(8, b.bytes())], [good]])
    assert r.exit_code == 0, r.stderr
    assert "reference overflow (pps)" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("crop", [(0, 0, 8, 0), (0, 0, 0, 8)])
def test_crop_removes_entire_picture_height(run_cli, tmp_path, crop):
    stream = sps(crop=crop)+sps()+pps()+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame())
    assert f"crop values invalid {' '.join(map(str, crop))} / 16 16" in r.stderr


def test_422_crop_units(run_cli, tmp_path):
    stream = sps(chroma=2, crop=(0, 1, 0, 1))+pps()
    stream += nal(5, pcm(header(), chroma=2).bytes())
    # 4:2:2 uses two luma samples per horizontal crop unit and one per
    # vertical crop unit; decoded planes have 14x15, 7x15, 7x15 samples.
    r = decode(run_cli, tmp_path, stream, bytes([128])*(14*15+2*7*15),
               ("-err_detect", "explode"))
    assert r.stderr == ""


def test_late_malformed_sei_in_frame_thread_packet(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad = nal(6, b"\x01\x0a\x00\x80", ref=0)
    r = packet_cli(run_cli, tmp_path, [[good],
                   [nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes()), bad], [good]],
                   options=("-threads", "3", "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    assert "SEI type 1 size 10 truncated at 1" in r.stderr, r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr, r.stderr


def test_zero_sei_padding_terminates_messages(run_cli, tmp_path):
    stream = sps()+pps()+nal(6, b"\x00\x00\x01\x80", ref=0)
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-err_detect", "explode"))
    assert r.stderr == ""
