"""Less common slice syntax and parameter storage limits through ffmpeg."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_residual import cavlc
from test_r1_h264_motion import inter_mb
from test_r3_h264_packets import packet_cli


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (0, 1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("mode", ["pcm", "i4", "i8", "i16"])
def test_b_slice_cavlc_intra_macroblocks(run_cli, tmp_path, chroma, depth, mode):
    stream = sps(chroma=chroma, depth=depth)+pps(transform=mode == "i8")
    stream += nal(5, pcm(header(), chroma=chroma, depth=depth).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0)
    if mode == "pcm":
        pcm(b, kind=1, chroma=chroma, depth=depth)
    else:
        b.ue(0).ue(26 if mode == "i16" else 23)
        if mode == "i8":
            b.u(1)
        if mode != "i16":
            b.s += "1"*(4 if mode == "i8" else 16)
        if chroma in (1, 2):
            b.ue(0)
        if mode == "i16":
            b.se(0)
            for _ in range(3 if chroma == 3 else 1):
                cavlc(b, {})
        else:
            b.ue(3 if chroma in (1, 2) else 1)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma, depth=depth)*3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("kind,shape,sub", [(0, 3, i) for i in range(4)] +
                         [(1, 22, i) for i in range(13)])
def test_subpartitions_with_transform8_permitted(run_cli, tmp_path, kind, shape, sub):
    stream = sps()+pps(transform=True)+nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    b = header(kind=kind, idr=False, frame=2, poc=2, ref=0)
    inter_mb(b, kind, shape, sub)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3, ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("fields,index", [(False, 32), (True, 64)])
def test_reorder_long_reference_index_overflow(run_cli, tmp_path, fields, index):
    params = (sps(frame_only=not fields), pps())
    b = header(frame_only=not fields)
    for _ in range(2 if fields else 1):
        pcm(b)
    good = nal(5, b.bytes())
    reorder = Bits().ue(2).ue(index).ue(3).s
    bad = nal(1, header(kind=0, idr=False, frame=1, poc=2,
                        frame_only=not fields, field=0 if fields else None,
                        reorder=reorder).ue(1).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]], params=params,
                   height=32 if fields else 16)
    assert r.exit_code == 0, r.stderr
    assert "long_term_pic_idx overflow" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("alpha,beta", [(-7, 0), (0, 7)])
def test_other_deblocking_offset_limits(run_cli, tmp_path, alpha, beta):
    good = nal(5, pcm(header()).bytes())
    bad = nal(1, pcm(header(idr=False, frame=1, poc=2, deblock=0,
                            alpha=alpha, beta=beta)).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]])
    assert r.exit_code == 0, r.stderr
    assert f"deblocking filter parameters {alpha} {beta} out of range" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("kind", [7, 8])
def test_parameter_set_storage_truncation(run_cli, tmp_path, kind):
    # Valid syntax followed by unused RBSP bytes exceeds the 4096-byte
    # retained copy without requiring a large decoded picture.
    unit = sps() if kind == 7 else pps()
    oversized = unit + b"\xff"*8192
    stream = sps()+pps()+oversized+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert f"Truncating likely oversized {'SPS' if kind == 7 else 'PPS'}" in r.stderr


def test_constrained_extended_profile_ignores_pps_extension(run_cli, tmp_path):
    stream = sps(profile=88, constraints=0x80)+pps(extra=True)
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "verbose"))
    assert "Current profile doesn't provide more RBSP data in PPS, skipping" in r.stderr
