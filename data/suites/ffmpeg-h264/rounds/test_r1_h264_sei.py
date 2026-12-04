import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps


def sei(kind, payload):
    def number(v):
        return b"\xff" * (v//255) + bytes([v%255])
    return nal(6, number(kind) + number(len(payload)) + payload + b"\x80", ref=0)


def vui(nal_hrd=True, vcl_hrd=False, timing=True, reorder=0, tick=1, scale=50):
    b = Bits().u(0).u(0).u(1).u(5, 3).u(0).u(1).u(1, 8).u(1, 8).u(1, 8)
    b.u(1).ue(0).ue(0).u(timing)
    if timing:
        b.u(tick, 32).u(scale, 32).u(1)
    for present in (nal_hrd, vcl_hrd):
        b.u(present)
        if present:
            b.ue(0).u(0, 4).u(0, 4).ue(10).ue(20).u(1)
            b.u(4, 5).u(4, 5).u(4, 5).u(5, 5)
    if nal_hrd or vcl_hrd:
        b.u(0)
    b.u(1).u(1).u(1).ue(0).ue(0).ue(4).ue(4).ue(reorder).ue(2)
    return b.s


@pytest.mark.parametrize("hrd", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("pic_struct", range(9))
@pytest.mark.parametrize("timestamp", ["absent", "full", "seconds", "minutes", "hours"])
def test_picture_timing(run_cli, tmp_path, hrd, pic_struct, timestamp):
    stream = sps(vui=vui(*hrd)) + pps()
    buf = Bits().ue(0)
    for flag in hrd:
        if flag:
            buf.u(3, 5).u(1, 5)
    stream += sei(0, buf.bytes())
    b = Bits()
    if any(hrd):
        b.u(2, 5).u(0, 5)
    b.u(pic_struct, 4)
    for _ in range((1, 1, 1, 2, 2, 3, 3, 2, 3)[pic_struct]):
        b.u(timestamp != "absent")
        if timestamp != "absent":
            b.u(1, 2).u(0).u(3, 5).u(timestamp == "full").u(0).u(1).u(4, 8)
            if timestamp == "full":
                b.u(5, 6).u(6, 6).u(7, 5)
            else:
                b.u(1).u(5, 6).u(timestamp != "seconds")
                if timestamp != "seconds":
                    b.u(6, 6).u(timestamp == "hours")
                    if timestamp == "hours":
                        b.u(7, 5)
            if any(hrd):
                b.u(0, 5)
            else:
                b.u(0, 24)  # default SPS time_offset_length
    stream += sei(1, b.bytes()) + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug", "-err_detect", "explode"))
    assert f"ct_type:{0 if timestamp == 'absent' else 2:X} pic_struct:{pic_struct}" in r.stderr


@pytest.mark.parametrize("payload,message", [
    (bytes([0, 0, 0, 255, 0, 255]), "green_metadata_period_type: 0"),
    (bytes([0, 2, 0, 10, 0, 255, 0, 255]), "green_metadata_num_seconds: 10"),
    (bytes([0, 3, 0, 20, 0, 255, 0, 255]), "green_metadata_num_pictures: 20"),
    (bytes([1, 0, 0, 100]), "xsd_metric_value: 1.000000"),
    (bytes([1, 1, 0, 100]), "xsd_metric_type: 1"),
    (bytes([2]), "green_metadata_type: 2"),
])
def test_green_metadata(run_cli, tmp_path, payload, message):
    stream = sps() + pps() + sei(56, payload) + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug", "-debug", "green_metadata"))
    assert message in r.stderr


@pytest.mark.parametrize("arrangement", range(8))
@pytest.mark.parametrize("interpretation", [1, 2])
def test_stereo_frame_packing(run_cli, tmp_path, arrangement, interpretation):
    b = Bits().ue(0).u(0).u(arrangement, 7).u(0).u(interpretation, 6)
    b.u(0, 6)
    if arrangement != 5:
        b.u(0, 16)
    b.u(0, 8).ue(0).u(0)
    stream = sps() + pps() + sei(45, b.bytes()) + nal(5, pcm(header()).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(), ("-export_side_data", "+venc_params+mvs+film_grain"))


@pytest.mark.parametrize("payload,message", [
    (sei(1, b"\x00"*41), "Picture timing SEI payload too large"),
    (sei(6, Bits().ue(65536).u(0, 4).bytes()), "recovery_frame_cnt 65536 is out of range"),
    (sei(0, Bits().ue(1).bytes()), "non-existing SPS 1 referenced in buffering period"),
    (nal(6, b"\x01\x0a\x00\x80", ref=0), "SEI type 1 size 10 truncated at 1"),
    (sei(6, b""), "SEI type 6 overread by 5 bits"),
    (sei(300, b"x"*260), "unknown SEI type 300"),
])
def test_sei_diagnostics(run_cli, tmp_path, payload, message):
    stream = sps() + pps() + payload + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert message in r.stderr


@pytest.mark.parametrize("tick,scale,reorder,message", [
    (0, 50, 0, "time_scale/num_units_in_tick invalid or unsupported (50/0)"),
    (1, 0, 0, "time_scale/num_units_in_tick invalid or unsupported (0/1)"),
    (1, 50, 17, "Clipping illegal num_reorder_frames 17"),
])
def test_vui_diagnostics(run_cli, tmp_path, tick, scale, reorder, message):
    bad = sps(vui=vui(False, False, tick=tick, scale=scale, reorder=reorder))
    stream = bad + sps() + pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame())
    assert message in r.stderr


@pytest.mark.parametrize("recovery", [0, 1, 3])
@pytest.mark.parametrize("late", [False, True])
def test_recovery_point(run_cli, tmp_path, recovery, late):
    message = sei(6, Bits().ue(recovery).u(1).u(0).u(0, 2).bytes())
    picture = nal(1, pcm(header(idr=False)).bytes())
    stream = sps() + pps() + (picture + message if late else message + picture)
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    decode(run_cli, tmp_path, stream, flat_frame()*2, ("-flags2", "+showall", "-flags", "+output_corrupt"))
