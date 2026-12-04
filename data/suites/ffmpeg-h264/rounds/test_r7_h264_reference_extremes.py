"""Long reference fields and clipped picture-order distances."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_sei import sei


@pytest.mark.parametrize("first_parity", [0, 1])
@pytest.mark.parametrize("threads", [1, 3])
def test_single_reference_dpb_complementary_fields(run_cli, tmp_path, first_parity, threads):
    stream = sps(frame_only=False, refs=1)+pps()
    for frame in range(4):
        for parity in (first_parity, first_parity ^ 1):
            idr = frame == 0 and parity == first_parity
            stream += nal(5 if idr else 1,
                          pcm(header(idr=idr, frame=frame, poc=2*frame+parity,
                                     frame_only=False, field=parity)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*4,
               ("-threads", str(threads), "-debug", "mmco", "-loglevel", "debug"))
    assert "4 frames decoded; 0 decode errors" in r.stderr
    assert "mmco:1" in r.stderr


@pytest.mark.parametrize("first_parity", [0, 1])
@pytest.mark.parametrize("index", [0, 1])
def test_long_reference_complementary_field_assignment(run_cli, tmp_path, first_parity, index):
    stream = sps(frame_only=False, refs=4)+pps()
    stream += nal(5, pcm(header(frame_only=False, field=first_parity,
                                poc=first_parity, long_idr=True)).bytes())
    marking = Bits().ue(6).ue(index).ue(0).s
    stream += nal(1, pcm(header(idr=False, frame_only=False, field=first_parity ^ 1,
                                poc=first_parity ^ 1, marking=marking)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32),
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "1 frames decoded; 0 decode errors" in r.stderr
    if index:
        assert "mmco: cannot assign current picture to 2 long term references" in r.stderr
    else:
        assert "mmco:6 0 0" in r.stderr


def wide_poc_sps():
    b = Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(1)
    b.ue(0).ue(0).u(0).u(0).ue(0).ue(0).ue(12)
    b.ue(4).u(1).ue(0).ue(0).u(1).u(1).u(0).u(0)
    return nal(7, b.bytes())


def wide_header(poc, **kwargs):
    b = header(poc=0, **kwargs)
    pos = len(Bits().ue(0).ue(kwargs.get("kind", 2)).ue(0).u(kwargs.get("frame", 0), 4).s)
    if kwargs.get("idr", True):
        pos += 1  # idr_pic_id=0
    b.s = b.s[:pos]+Bits().u(poc % 65536, 16).s+b.s[pos+4:]
    return b


@pytest.mark.parametrize("poc0,poc1,current", [(0, 300, -1000), (0, 300, 1000),
                                               (300, 0, -1000), (300, 0, 1000),
                                               (0, 1, 300), (0, 1, -300)])
@pytest.mark.parametrize("spatial", [False, True])
def test_clipped_implicit_weight_and_temporal_distance(run_cli, tmp_path, poc0, poc1, current, spatial):
    stream = wide_poc_sps()+pps(bipred=2)
    stream += nal(5, pcm(wide_header(poc0)).bytes())
    stream += nal(1, wide_header(poc1, kind=0, idr=False, frame=1).ue(1).bytes())
    stream += nal(1, wide_header(current, kind=1, idr=False, frame=2,
                                ref=0, spatial=spatial).ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-threads", "3", "-err_detect", "explode"))
    assert r.stderr == ""


def test_buffering_period_sps_id_exceeds_standard_limit(run_cli, tmp_path):
    stream = sps()+pps()+sei(0, Bits().ue(32).bytes())+nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame())
    # The five-bit Golomb reader returns its sentinel 31 for this code.
    assert "non-existing SPS 31 referenced in buffering period" in r.stderr


def test_cancel_stereo_arrangement(run_cli, tmp_path):
    stream = sps()+pps()+sei(45, Bits().ue(0).u(1).u(0).bytes())
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-err_detect", "explode"))
    assert r.stderr == ""


def cycle_sps(offset):
    b = Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(1)
    b.ue(0).ue(0).u(0).u(0).ue(0).ue(1).u(1)
    b.se(0).se(0).ue(1).se(offset)
    b.ue(4).u(1).ue(0).ue(0).u(1).u(1).u(0).u(0)
    return nal(7, b.bytes())


@pytest.mark.parametrize("threads", [1, 3])
def test_temporal_scale_poc_difference_overflows_int(run_cli, tmp_path, threads):
    # Type 1 with delta_pic_order_always_zero_flag needs no per-slice POC
    # fields, just as type 2. Each POC fits int32, but their difference does
    # not. Replacing SPS cycle offsets keeps references of the same format.
    stream = cycle_sps(-2147483647)+pps()
    stream += nal(5, pcm(header(poc_type=2)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc_type=2)).bytes())
    stream += cycle_sps(1073741823)+pps()
    stream += nal(1, pcm(header(idr=False, frame=2, poc_type=2)).bytes())
    b = Bits().ue(0).ue(1).ue(0).u(3, 4).u(0).u(0)
    # Explicitly select frame 1 in L0 and frame 2 in L1, independently of
    # their very distant POCs. The B picture is non-reference.
    b.u(1).ue(0).ue(1).ue(3).u(1).ue(0).ue(0).ue(3)
    b.se(0).ue(1).ue(1)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*4,
               ("-threads", str(threads), "-loglevel", "debug", "-err_detect", "explode"))
    assert "pocdiff overflow" in r.stderr
    assert "pocdiff0 overflow" in r.stderr
    assert "4 frames decoded; 0 decode errors" in r.stderr
