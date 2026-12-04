"""A bad NAL followed by an independently decodable IDR must be diagnosed."""
import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps


def high_prefix():
    return Bits().u(100, 8).u(0, 8).u(30, 8).ue(0)


def base_prefix():
    return Bits().u(66, 8).u(0, 8).u(30, 8).ue(0)


BAD_SETS = [
    
    (nal(7, high_prefix().ue(4).bytes()), "chroma_format_idc 4"),
    (nal(7, high_prefix().ue(3).u(1).bytes()), "separate color planes are not supported"),
    (nal(7, high_prefix().ue(1).ue(0).ue(1).bytes()), "Different chroma and luma bit depth"),
    (nal(7, high_prefix().ue(1).ue(7).ue(7).bytes()), "illegal bit depth value (15, 15)"),
    (nal(7, base_prefix().ue(13).bytes()), "log2_max_frame_num_minus4 out of range (0-12): 13"),
    (nal(7, base_prefix().ue(0).ue(0).ue(13).bytes()), "log2_max_poc_lsb (13) is out of range"),
    (nal(7, base_prefix().ue(0).ue(3).bytes()), "illegal POC type 3"),
    (nal(7, base_prefix().ue(0).ue(1).u(0).se(0).se(0).ue(256).bytes()), "poc_cycle_length overflow 256"),
    (sps(refs=17), "too many reference frames 17"),
    (sps(crop=(0, 8, 0, 0)), "crop values invalid 0 8 0 0 / 16 16"),
    (nal(8, Bits().ue(256).bytes()), "pps_id 256 out of range"),
    (pps(sid=31), "sps_id 31 out of range"),
    (nal(8, Bits().ue(0).ue(0).u(0).u(0).ue(1).ue(0).bytes()), "FMO"),
    (pps(refs=33), "reference overflow (pps)"),
    (sps(depth=11) + pps(), "Unimplemented luma bit depth=11"),
    (sps(depth=13) + pps(), "Unimplemented luma bit depth=13"),
    (sps(scaling=Bits().u(1).se(128).s), "delta scale 128 is invalid"),
]


@pytest.mark.parametrize("bad,message", BAD_SETS)
def test_bad_parameter_set_recovery(run_cli, tmp_path, bad, message):
    stream = sps() + bad + sps() + pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "debug"))
    assert message in r.stderr


BAD_SLICES = [
    (nal(5, Bits().ue(0).ue(10).bytes()), "slice type 10 too large at 0", pps()),
    (nal(5, header(kind=0).bytes()), "A non-intra slice in an IDR NAL unit.", pps()),
    (nal(5, header(pid=256).bytes()), "pps_id 256 out of range", pps()),
    (nal(5, header(pid=1).bytes()), "non-existing PPS 1 referenced", pps()),
    (nal(5, header(first=1).bytes()), "first_mb_in_slice overflow", pps()),
    (nal(5, header(qp_delta=26).bytes()), "QP 52 out of range", pps()),
    (nal(5, header(deblock=3).bytes()), "deblocking_filter_idc 3 out of range", pps()),
    (nal(5, header(deblock=0, alpha=7).bytes()), "deblocking filter parameters 7 0 out of range", pps()),
    (nal(5, header(deblock=0, beta=-7).bytes()), "deblocking filter parameters 0 -7 out of range", pps()),
    (nal(1, header(kind=0, idr=False, override=33).bytes()), "reference overflow", pps()),
    (nal(1, header(kind=0, idr=False, reorder=Bits().ue(4).s).bytes()), "illegal modification_of_pic_nums_idc 4", pps()),
    (nal(1, header(kind=0, idr=False, marking=Bits().ue(7).s).bytes()), "illegal memory management control operation 7", pps()),
    (nal(1, header(kind=0, idr=False, marking=Bits().ue(6).ue(32).s).bytes()), "illegal long ref in memory management control operation 6", pps()),
    (nal(1, header(kind=0, idr=False, cabac=True, cabac_init=3).bytes()), "cabac_init_idc 3 overflow", pps(cabac=True)),
    (nal(5, header().ue(26).bytes()), "mb_type 26 in I slice too large at 0 0", pps()),
    (nal(5, header().ue(25).bytes()), "Not enough data for an intra PCM block.", pps()),
    (nal(1, header(kind=0, idr=False).ue(2).bytes()), "mb_skip_run 2 is invalid", pps()),
    (nal(1, header(kind=0, idr=False).ue(0).ue(3).ue(4).bytes()), "P sub_mb_type 4 out of range at 0 0", pps()),
    (nal(1, header(kind=1, idr=False).ue(0).ue(22).ue(13).bytes()), "B sub_mb_type 13 out of range at 0 0", pps()),
    (nal(5, header().ue(0).u(65535, 16).ue(0).ue(48).bytes()), "cbp too large (48) at 0 0", pps()),
    (nal(5, header().ue(3).ue(0).se(200).bytes()), "dquant out of range (200) at 0 0", pps()),
    (nal(5, header().ue(3).ue(4).bytes()), "out of range intra chroma pred mode", pps()),
]


@pytest.mark.parametrize("bad,message,parameters", BAD_SLICES)
def test_bad_slice_recovery(run_cli, tmp_path, bad, message, parameters):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    stream += parameters + bad + nal(9, b"\xf0", ref=0)
    stream += sps() + pps() + nal(5, pcm(header(frame=1)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2, ("-err_detect", "explode"))
    assert message in r.stderr
