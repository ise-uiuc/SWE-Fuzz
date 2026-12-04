import hashlib

import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps


@pytest.mark.parametrize("opcode,args,long_idr", [
    (1, [0], False), (2, [0], True), (3, [0, 1], False),
    (4, [0], True), (5, [], False), (6, [1], False), (6, [0], True),
])
def test_mmco_operations(run_cli, tmp_path, opcode, args, long_idr):
    marking = Bits().ue(opcode)
    for arg in args:
        marking.ue(arg)
    marking.ue(0)
    stream = sps(refs=4) + pps() + nal(5, pcm(header(long_idr=long_idr)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2, marking=marking.s)).bytes())
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*3, ("-loglevel", "debug", "-debug", "mmco"))
    assert f"mmco:{opcode} " in r.stderr


@pytest.mark.parametrize("op", [0, 1, 2])
@pytest.mark.parametrize("kind", [0, 1])
def test_reference_reordering(run_cli, tmp_path, op, kind):
    stream = sps(refs=4) + pps() + nal(5, pcm(header(long_idr=op == 2)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=4)).bytes())
    reorder = Bits().ue(op).ue(0 if op != 1 else 14).ue(3).s
    b = header(kind=kind, idr=False, frame=2, poc=2, ref=0, reorder=reorder)
    stream += nal(1, b.ue(1).bytes(), ref=0)
    decode(run_cli, tmp_path, stream, flat_frame()*3, ("-debug", "mmco", "-threads", "2"))


@pytest.mark.parametrize("depth,chroma", [(8, 1), (10, 1), (8, 3)])
@pytest.mark.parametrize("skip_gray,noref_gray", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_frame_number_gaps(run_cli, tmp_path, depth, chroma, skip_gray, noref_gray):
    stream = sps(depth=depth, chroma=chroma, refs=4) + pps()
    stream += nal(5, pcm(header(), depth=depth, chroma=chroma).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=4, poc=8).ue(1).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=7, poc=14).ue(1).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)*3,
               ("-skip_gray", str(skip_gray), "-noref_gray", str(noref_gray), "-loglevel", "debug"))
    assert "Frame num gap 4 0" in r.stderr
    assert "Frame num gap 7 4" in r.stderr


@pytest.mark.parametrize("extension", ["mp4", "mkv", "ts"])
@pytest.mark.parametrize("options", [(), ("-threads", "2", "-thread_type", "frame"),
    ("-is_avc", "1", "-nal_length_size", "4"), ("-flags2", "+chunks")])
def test_container_decode(run_cli, tmp_path, extension, options):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())
    src = tmp_path / "source.264"
    dst = tmp_path / ("video." + extension)
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "error", "-r", "25", "-f", "h264", "-i", str(src),
                "-c:v", "copy", "-y", str(dst))
    assert r.exit_code == 0, r.stderr
    r = run_cli("-hide_banner", "-loglevel", "error", "-threads", "1", *options, *(("-f", "mpegts") if extension == "ts" else ()), "-i", str(dst),
                "-map", "0:v:0", "-fps_mode", "passthrough", "-c:v", "rawvideo", "-threads", "1",
                "-f", "framemd5", "-")
    assert r.exit_code == 0, r.stderr
    rows = [line.split(",") for line in r.stdout.splitlines() if not line.startswith("#")]
    assert len(rows) == 2
    assert [int(row[4]) for row in rows] == [384, 384]
    assert [row[5].strip() for row in rows] == [hashlib.md5(flat_frame()).hexdigest()]*2


@pytest.mark.parametrize("options", [(), ("-flags2", "+chunks"), ("-flags2", "+showall"),
    ("-err_detect", "careful+compliant+aggressive"), ("-export_side_data", "+venc_params+mvs"),
    ("-skip_idct", "all"), ("-skip_frame", "all")])
def test_null_sink_and_ignored_nals(run_cli, tmp_path, options):
    stream = sps() + pps()
    for kind in (9, 10, 11, 12, 13, 19, 20, 21, 22):
        stream += nal(kind, b"\xff\x80", ref=0)
    stream += nal(5, pcm(header()).bytes())
    src = tmp_path / "nals.h264"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1", *options,
                "-f", "h264", "-i", str(src), "-f", "null", "-")
    if options == ("-skip_frame", "all"):
        assert r.exit_code == 183
        assert "Cannot determine format of input 0:0 after EOF" in r.stderr
    else:
        assert r.exit_code == 0, r.stderr
        assert "Unknown NAL code: 22" in r.stderr


@pytest.mark.parametrize("profile", [66, 77, 88, 110, 122, 244, 44, 83, 86, 118, 128, 138, 144])
def test_profiles_and_pps_extensions(run_cli, tmp_path, profile):
    stream = sps(profile=profile, constraints=0x40 if profile in (66, 77, 88) else 0)
    stream += pps(extra=True, order=True, redundant=True, chroma_offset=2, second_offset=-2)
    stream += nal(5, pcm(header(order=True, redundant=True)).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(), ("-debug", "pict"))
