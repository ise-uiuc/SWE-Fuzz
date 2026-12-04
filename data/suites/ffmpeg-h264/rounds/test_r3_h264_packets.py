"""Matroska blocks preserve packet boundaries for slice consistency checks."""
import struct

import pytest

from test_r1_h264_syntax import Bits, flat_frame, header, nal, pcm, pps, sps


def element(ident, data):
    width = next(n for n in range(1, 9) if len(data) < (1 << (7*n))-1)
    size = ((1 << (7*width)) | len(data)).to_bytes(width, "big")
    return bytes.fromhex(ident) + size + data


def integer(ident, value):
    return element(ident, value.to_bytes(max(1, (value.bit_length()+7)//8), "big"))


def avcc(params, length_size=4):
    sp, pp = params
    sp, pp = sp[4:], pp[4:]
    return (b"\x01" + sp[1:4] + bytes([0xfc+length_size-1, 0xe1])
            + struct.pack(">H", len(sp)) + sp + b"\x01" + struct.pack(">H", len(pp)) + pp)


def matroska(packets, *, width=16, height=16, params=None, length_size=4):
    private = avcc(params or (sps(), pps()), length_size)
    ebml = integer("4286", 1) + integer("42f7", 1) + integer("42f2", 4) + integer("42f3", 8)
    ebml += element("4282", b"matroska") + integer("4287", 4) + integer("4285", 2)
    info = integer("2ad7b1", 1000000) + element("4d80", b"pytest") + element("5741", b"pytest")
    track = integer("d7", 1) + integer("73c5", 1) + integer("83", 1)
    track += element("86", b"V_MPEG4/ISO/AVC") + element("63a2", private)
    track += element("e0", integer("b0", width) + integer("ba", height))
    cluster = integer("e7", 0)
    for index, units in enumerate(packets):
        packet = units if isinstance(units, bytes) else b"".join(
            (len(unit)-4).to_bytes(length_size, "big")+unit[4:] for unit in units)
        cluster += element("a3", b"\x81"+struct.pack(">h", index*40)+b"\x80"+packet)
    segment = element("1549a966", info) + element("1654ae6b", element("ae", track)) + element("1f43b675", cluster)
    return element("1a45dfa3", ebml) + element("18538067", segment)


def packet_cli(run_cli, tmp_path, packets, params=None, width=16, height=16, options=(), length_size=4):
    src = tmp_path / "packets.mkv"
    src.write_bytes(matroska(packets, params=params, width=width, height=height, length_size=length_size))
    return run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1", *options,
                   "-err_detect", "explode", "-i", str(src), "-f", "null", "-")


def test_matroska_packet_boundaries(run_cli, tmp_path):
    r = packet_cli(run_cli, tmp_path, [[nal(5, pcm(header()).bytes())],
        [nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())]])
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("case,message", [
    ("frame_num", "Frame num change from 1 to 2"),
    ("pps_transform", "PPS changed between slices"),
    ("pps_sps", "PPS changed between slices"),
    ("sps_replace", "SPS changed in the middle of the frame"),
    ("droppable", "Changing field mode (3 -> 3) between slices is not allowed"),
    ("field_mode", "Changing field mode (3 -> 1) between slices is not allowed"),
])
@pytest.mark.parametrize("threads", [1, 3])
def test_slice_consistency_within_one_packet(run_cli, tmp_path, case, message, threads):
    interlaced = case == "field_mode"
    params = (sps(width=2, frame_only=not interlaced), pps())
    good = header(frame_only=not interlaced)
    for _ in range(4 if interlaced else 2):
        pcm(good)
    packet = [nal(1, pcm(header(idr=False, frame=1, poc=2, frame_only=not interlaced)).bytes())]
    kw = dict(idr=False, frame=1, poc=2, first=1, frame_only=not interlaced)
    if case == "frame_num":
        kw["frame"] = 2
    elif case == "pps_transform":
        packet.append(pps(pid=1, transform=True))
        kw["pid"] = 1
    elif case == "pps_sps":
        packet += [sps(width=2, sid=1), pps(pid=1, sid=1)]
        kw["pid"] = 1
    elif case == "sps_replace":
        packet += [sps(width=2, refs=3), pps()]
    elif case == "droppable":
        kw["ref"] = 0
    elif case == "field_mode":
        kw["field"] = 0
    packet.append(nal(1, pcm(header(**kw)).bytes(), ref=kw.get("ref", 3)))
    good_nal = nal(5, good.bytes())
    r = packet_cli(run_cli, tmp_path, [[good_nal], packet, [params[0], params[1], good_nal]],
                   params=params, width=32, height=32 if interlaced else 16,
                   options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert message in r.stderr


@pytest.mark.parametrize("length_size", [1, 2, 3, 4])
@pytest.mark.parametrize("chunks", [False, True])
def test_avc_nal_length_sizes(run_cli, tmp_path, length_size, chunks):
    b = header().ue(0)
    b.s += "1"*16
    b.ue(0).ue(3)
    r = packet_cli(run_cli, tmp_path, [[nal(5, b.bytes())]], length_size=length_size,
                   options=("-flags2", "+chunks") if chunks else ())
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("case", ["valid", "no_sps", "long_sps", "wrong_sps", "no_pps", "long_pps", "wrong_pps"])
def test_inband_avc_configuration_record(run_cli, tmp_path, case):
    config = bytearray(avcc((sps(), pps())))
    pps_count = 8+len(sps())-4
    if case == "no_sps":
        config[5] = 0xe0
    elif case == "long_sps":
        config[6:8] = b"\xff\xff"
    elif case == "wrong_sps":
        config[8] = 0x68
    elif case == "no_pps":
        config[pps_count] = 0
    elif case == "long_pps":
        config[pps_count+1:pps_count+3] = b"\xff\xff"
    elif case == "wrong_pps":
        config[pps_count+3] = 0x67
    good = [nal(5, pcm(header()).bytes())]
    r = packet_cli(run_cli, tmp_path, [good, bytes(config), good])
    assert r.exit_code == 0, r.stderr
    if case == "valid":
        assert "2 frames decoded; 0 decode errors" in r.stderr
    else:
        assert "Error splitting the input into NAL units." in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_switch_between_annex_b_and_avc_packets(run_cli, tmp_path, threads):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], good, [good]], options=("-threads", str(threads)))
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("threads,thread_type,message", [
    (1, "frame", "Broken frame packetizing"),
    (3, "slice", "Broken frame packetizing"),
])
def test_multiple_idrs_in_one_packet(run_cli, tmp_path, threads, thread_type, message):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good, good], [good]],
                   options=("-threads", str(threads), "-thread_type", thread_type))
    assert r.exit_code == 0, r.stderr
    assert message in r.stderr


def test_redundant_slice_is_discarded(run_cli, tmp_path):
    params = (sps(), pps(redundant=True))
    good = nal(5, pcm(header(redundant=True)).bytes())
    b = header(idr=False, frame=0, redundant=True)
    prefix = Bits().ue(0).ue(2).ue(0).u(0, 4).u(0, 4).s
    b.s = b.s[:len(prefix)] + Bits().ue(1).s + b.s[len(prefix)+1:]
    redundant = nal(1, pcm(b, value=0).bytes())
    r = packet_cli(run_cli, tmp_path, [[good, redundant]], params=params)
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("chunks", [False, True])
def test_end_sequence_packet_flushes_delayed_picture(run_cli, tmp_path, chunks):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [nal(10, b"\x80", ref=0)]],
                   options=("-flags2", "+chunks") if chunks else ())
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr
