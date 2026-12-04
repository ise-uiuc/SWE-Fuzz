import pytest
from test_r1_h264_syntax import decode, flat_frame, header, nal, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import residual_cabac
from test_r4_h264_chroma_blocks import DC422
from test_r5_h264_reconstruction import put_sample


from test_r1_h264_intra_modes import ORDER
from test_r5_h264_coded_blocks import EarlyLast8
# ---- targeted: h264_cabac__decode_cabac_residual_nondc_internal ----
# Decode tiny CABAC streams through ffmpeg and check every output sample.
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("ac", [False, True])
@pytest.mark.parametrize("dc", [False, True])
def test_cabac_intra16_all_444_planes(run_cli, tmp_path, depth, ac, dc):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, ac).bin(7, 0).bin(9, 1).bin(10, 0)
    c.bin(60, 0)
    expected = bytearray(flat_frame(chroma=3, depth=depth))
    for plane in range(3):
        residual_cabac(c, {0: 2} if dc else {}, cat=(0, 6, 10)[plane],
                       ctx=(88, 463, 475)[plane])
        if dc:
            put_sample(expected, plane*256, (1 << (depth-1))+2, depth)
        if ac:
            cache = [[0]*4 for _ in range(4)]
            for i, raster in enumerate(ORDER):
                x, y = raster % 4, raster // 4
                ctx = int(cache[y][x-1] > 0) if x else 1
                ctx += 2*int(cache[y-1][x] > 0) if y else 2
                residual_cabac(c, {0: -1} if i == 0 else {},
                               cat=(1, 7, 11)[plane], maxcoeff=15,
                               ctx=(89, 464, 476)[plane]+ctx)
                cache[y][x] = int(i == 0)
            put_sample(expected, plane*256+1, (1 << (depth-1))-1, depth)
    stream = sps(chroma=3, depth=depth, bypass=True, profile=244)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("chroma,active", [(3, None), (3, 0), (3, 1), (3, 2), (1, 0)])
def test_cabac_bottom_right_residual(run_cli, tmp_path, depth, large, chroma, active):
    c = Cabac(qp=0)
    c.bin(3, 0)
    if large:
        c.bin(399, 1)
    for _ in range(4 if large else 16):
        c.bin(68, 1)
    if chroma != 3:
        c.bin(64, 0)
    for ctx, value in ((73, 0), (74, 0), (75, 0), (76, 1)):
        c.bin(ctx, value)
    if chroma != 3:
        c.bin(77, 0)
    c.bin(60, 0)
    for plane in range(3 if chroma == 3 else 1):
        if large:
            cat = (5, 9, 13)[plane]
            if chroma == 3:
                c.bin((1012, 1016, 1020)[plane], active == plane)
            if active == plane:
                residual_cabac(EarlyLast8(c, cat).start(), {63: -1},
                               cat=cat, cbf=False, maxcoeff=64)
        else:
            for block in range(4):
                residual_cabac(c, {15: -1} if active == plane and block == 3 else {},
                               cat=(2, 8, 12)[plane], ctx=(93, 468, 480)[plane])
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    if active is not None:
        put_sample(expected, active*256+255, (1 << (depth-1))-1, depth)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=True, transform=large)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 2])
def test_cabac_subsampled_chroma_ac(run_cli, tmp_path, depth, chroma):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 1).bin(9, 1).bin(10, 0)
    c.bin(64, 0).bin(60, 0).bin(88, 0).bin(100, 0).bin(100, 0)
    for _ in range(2):
        residual_cabac(c, {0: -1}, cat=4, ctx=104, maxcoeff=15)
        for ctx in [104, 104, 101]+([102, 101, 102, 101] if chroma == 2 else []):
            c.bin(ctx, 0)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    for start in (256, 256+64*chroma):
        put_sample(expected, start+1, (1 << (depth-1))-1, depth)
    r = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert r.stderr == ""

from test_r1_h264_cabac import i_flat
from test_r1_h264_cabac_motion import inter
from test_r1_h264_residual import test_cabac_dc_lossless as _dc_case, test_residual_transform_sizes as _transform_case
from test_r4_h264_chroma_blocks import test_chroma_residual_neighbor_contexts as _chroma_case


# ---- targeted: h264_cabac__ff_h264_decode_mb_cabac_and2 ----
# Exercise CABAC macroblocks through Annex B input and exact raw-video output.
PARTITIONS = (
    [(0, mb, 0) for mb in range(4)]
    + [(0, 3, sub) for sub in range(1, 4)]
    + [(1, mb, 0) for mb in range(23)]
    + [(1, 22, sub) for sub in range(1, 13)]
)


@pytest.mark.parametrize("kind,mb_type,sub", PARTITIONS)
def test_cabac_prediction_partitions(run_cli, tmp_path, kind, mb_type, sub):
    c = Cabac()
    i_flat(c, "i8")
    # Enable the 8x8 intra transform in the parameter set.
    stream = sps() + pps(cabac=True, transform=True)
    stream += nal(5, cabac_slice(header(), c))
    c = Cabac(0).bin(11, 1)
    stream += nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=4, cabac=True), c))
    c = Cabac(kind)
    inter(c, kind, mb_type, sub, mv=(1, -3))
    stream += nal(1, cabac_slice(header(kind=kind, idr=False, frame=2, poc=2,
                                      ref=0, cabac=True), c), ref=0)
    result = decode(run_cli, tmp_path, stream, flat_frame() * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (2, 8), (2, 10)])
@pytest.mark.parametrize("pattern", ["dc_last", "dc_dense", "ac_last", "ac_dense", "alternating"])
def test_cabac_chroma_coefficients(run_cli, tmp_path, chroma, depth, pattern):
    _chroma_case(run_cli, tmp_path, "cabac", chroma, depth, pattern)


@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 8), (3, 8), (3, 10)])
@pytest.mark.parametrize("mode", ["i4", "i8"])
def test_cabac_plane_residuals(run_cli, tmp_path, chroma, depth, mode):
    _transform_case(run_cli, tmp_path, "cabac", mode, depth, chroma, 1)


@pytest.mark.parametrize("depth", [8, 10])
def test_cabac_luma_dc_coefficients(run_cli, tmp_path, depth):
    _dc_case(run_cli, tmp_path, depth, {0: 1, 3: -1, 15: 2})

from test_r1_h264_syntax import Bits, pcm
from test_r2_h264_direct import direct_stream
from test_r2_h264_direct import direct_sps, motion
from test_r3_h264_direct_refs import indexed_motion
from test_r3_h264_packets import packet_cli


# ---- targeted: h264_direct__pred_spatial_direct_motion_and3 ----
# Exercise H.264 direct prediction through complete Annex B CLI decodes.
@pytest.mark.parametrize("coltype,spatial,inference,colmv,neighbor", [
    ("p16", True, True, (0, 0), 1),
    ("p16", True, True, (7, -9), 3),
    ("b_l1", True, True, (0, 0), 2),
    ("b_l1", True, True, (7, -9), 3),
    ("p8", True, True, (0, 0), 3),
    ("p8", True, False, (0, 0), 3),
    ("p8", True, False, (7, -9), 3),
    ("p16", False, True, (7, -9), 3),
    ("p8", False, True, (7, -9), 3),
    ("intra", False, True, (0, 0), 3),
])
def test_progressive_direct(run_cli, tmp_path, coltype, spatial, inference,
                            colmv, neighbor):
    stream, _, frames = direct_stream(coltype, spatial, inference,
                                      colmv=colmv, neighbor=neighbor)
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 48) * frames,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("colmode,curmode", [("frame", "field"),
                                            ("field", "frame")])
@pytest.mark.parametrize("coltype", ["p16", "p8", "intra"])
@pytest.mark.parametrize("spatial", [False, True])
def test_mbaff_direct(run_cli, tmp_path, colmode, curmode, coltype, spatial):
    stream, _, frames = direct_stream(coltype, spatial, colmode=colmode,
                                      curmode=curmode)
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 96) * frames,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


def reference_grid(*, inference=True):
    stream = direct_sps(width=3, height=3, refs=4, inference=inference) + pps(refs=3)
    for frame in range(3):
        b = header(idr=frame == 0, frame=frame, poc=2 * frame)
        for _ in range(9):
            pcm(b)
        stream += nal(5 if frame == 0 else 1, b.bytes())
    return stream


@pytest.mark.parametrize("build", [1, 160])
def test_spatial_list1_colocated_zero_with_x264_compatibility(run_cli, tmp_path, build):
    stream = reference_grid()
    b = header(kind=1, idr=False, frame=3, poc=8)
    for _ in range(9):
        indexed_motion(b, 1, 2, 0)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=4, poc=6, ref=0, spatial=True)
    for index in range(9):
        if index == 4:
            motion(b, 1, 0)
        else:
            indexed_motion(b, 1, 3, 1, (5, -7))
    stream += nal(1, b.bytes(), ref=0)
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 48) * 5,
                    ("-x264_build", str(build), "-err_detect", "explode"))
    assert result.stderr == ""


def test_spatial_4x4_partial_col_zero_with_nonzero_reference(run_cli, tmp_path):
    stream = reference_grid(inference=False)
    b = header(kind=0, idr=False, frame=3, poc=8)
    for index in range(9):
        if index != 4:
            indexed_motion(b, 0, 0, 0)
            continue
        b.ue(0).ue(3)
        for _ in range(4):
            b.ue(3)  # P_L0_4x4
        for _ in range(4):
            b.ue(0)  # ref_idx_l0
        for part in range(16):
            b.se(4 if part % 4 == 1 else 0).se(0)
        b.ue(0)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=4, poc=6, ref=0, spatial=True)
    for index in range(9):
        if index == 4:
            motion(b, 1, 0)
        else:
            indexed_motion(b, 1, 1, 1, (5, -7))
    stream += nal(1, b.bytes(), ref=0)
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 48) * 5,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


def asymmetric_cycle_sps(offset):
    b = Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(1)
    b.ue(0).ue(0).u(0).u(0).ue(0).ue(1).u(1)
    b.se(0).se(-1).ue(1).se(offset)
    b.ue(4).u(1).ue(0).ue(0).u(1).u(1).u(0).u(0)
    return nal(7, b.bytes())


def test_colocated_top_poc_equals_sentinel_but_bottom_is_available(run_cli, tmp_path):
    # Both fields exist. The top POC is the valid int32 value INT_MAX,
    # while offset_for_top_to_bottom_field makes the bottom POC INT_MAX-1.
    # Replacing the cycle offset gives the current B picture a small POC.
    stream = asymmetric_cycle_sps(2147483647) + pps()
    stream += nal(5, pcm(header(poc_type=2)).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc_type=2)).bytes())
    stream += asymmetric_cycle_sps(1) + pps()
    b = header(kind=1, idr=False, frame=2, ref=0, spatial=False, poc_type=2)
    stream += nal(1, b.ue(1).bytes(), ref=0)
    result = decode(run_cli, tmp_path, stream, flat_frame() * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("mbaff", [False, True])
def test_later_slices_preserve_picture_mbaff_mode(run_cli, tmp_path, mbaff):
    stream = sps(width=2, frame_only=not mbaff, mbaff=mbaff) + pps()
    for first in range(2):
        b = header(first=first, frame_only=not mbaff)
        for index in range(2 if mbaff else 1):
            if mbaff and index == 0:
                b.u(0)
            pcm(b)
        stream += nal(5, b.bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(32, 32 if mbaff else 16),
                    ("-err_detect", "explode"))
    assert result.stderr == ""


def test_sps_mbaff_change_between_slices_is_rejected_before_direct_init(run_cli, tmp_path):
    params = (sps(width=2, frame_only=False), pps())
    b = header(frame_only=False)
    for _ in range(4):
        pcm(b)
    good = nal(5, b.bytes())
    first = nal(1, pcm(header(idr=False, frame=1, poc=2, frame_only=False)).bytes())
    second = nal(1, pcm(header(idr=False, frame=1, poc=2, first=1,
                               frame_only=False), mbaff=True).bytes())
    result = packet_cli(run_cli, tmp_path,
                        [[good], [first, sps(width=2, frame_only=False, mbaff=True), pps(), second],
                         [params[0], params[1], good]],
                        params=params, width=32, height=32)
    assert result.exit_code == 0, result.stderr
    assert "SPS changed in the middle of the frame" in result.stderr
    assert "Assertion" not in result.stderr

from test_r1_h264_sei import sei, vui
from test_r3_h264_packets import matroska
import test_r2_h264_changes as changes
import test_r5_h264_gap_state as gaps
import test_r9_h264_cli_metadata as metadata
import test_r9_h264_packet_state as packets


# ---- targeted: h264_slice__h264_field_start_and6 ----
# H.264 picture setup exercised through ordinary ffmpeg CLI invocations.
@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("options", [(), ("-flags2", "+chunks")])
def test_parameter_changes(run_cli, tmp_path, threads, options):
    changes.test_parameter_set_changes_reinitialize_decoder(run_cli, tmp_path, threads, options)


@pytest.mark.parametrize("sequence", [((0, 0), (0, 1)), ((0, 1), (0, 0)),
                                    ((0, 0), (1, 0), (1, 1)),
                                    ((0, 0), (1, 1), (1, 0))])
@pytest.mark.parametrize("threads", [1, 3])
def test_field_pairing(run_cli, tmp_path, sequence, threads):
    stream = sps(frame_only=False, refs=4) + pps()
    for index, (frame, field) in enumerate(sequence):
        b = header(idr=index == 0, frame=frame, poc=2*frame+field,
                   frame_only=False, field=field)
        stream += nal(5 if index == 0 else 1, pcm(b).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(16, 32),
           ("-threads", str(threads), "-err_detect", "explode"))


@pytest.mark.parametrize("allow", [False, True])
def test_frame_gaps(run_cli, tmp_path, allow):
    gaps.test_stale_gap_references_removed_after_nonreference_frames(run_cli, tmp_path, 1, allow)


@pytest.mark.parametrize("crop", [None, (1, 0, 0, 0), (0, 0, 1, 0)])
def test_caller_crop(run_cli, tmp_path, crop):
    gaps.test_container_dimensions_and_sps_crop_agree(run_cli, tmp_path, 31, 31, crop)


@pytest.mark.parametrize("interlaced", [False, True])
def test_timing_and_timecodes(run_cli, tmp_path, interlaced):
    metadata.test_picture_timing_timecode_side_data_preference(run_cli, tmp_path, True, interlaced)


@pytest.mark.parametrize("depth", [11, 13])
def test_unsupported_depth_rejected(run_cli, tmp_path, depth):
    packets.test_inband_unsupported_depth_pps(run_cli, tmp_path, depth)


@pytest.mark.parametrize("threads,thread_type,chunks", [(1, "frame", False), (3, "frame", True),
                                                      (3, "slice", True)])
def test_multiple_slices_without_pixels(run_cli, tmp_path, threads, thread_type, chunks):
    metadata.test_skip_prediction_and_idct_for_null_output(run_cli, tmp_path, threads, thread_type, chunks)


def null_decode(run_cli, tmp_path, packets, *, params=None, options=()):
    src = tmp_path / "picture-state.mkv"
    src.write_bytes(matroska(packets, params=params))
    return run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                   *options, "-i", str(src), "-f", "null", "-")


@pytest.mark.parametrize("explode", [False, True])
def test_gap_reference_overflow(run_cli, tmp_path, explode):
    # Two long-term pictures fill the SPS reference budget. The missing
    # frame 2 adds a short-term dummy and must discard it as overflow.
    good = nal(5, pcm(header(long_idr=True)).bytes())
    long_one = nal(1, pcm(header(idr=False, frame=1, poc=2,
                                marking=Bits().ue(6).ue(1).ue(0).s)).bytes())
    after_gap = nal(1, pcm(header(idr=False, frame=3, poc=6)).bytes())
    r = null_decode(run_cli, tmp_path, [[good], [long_one], [after_gap], [good]],
                    params=(sps(refs=2), pps()),
                    options=("-err_detect", "explode" if explode else "0"))
    assert r.exit_code == 0, r.stderr
    assert "Frame num gap 3 1" in r.stderr
    assert "number of reference frames (2+1) exceeds max" in r.stderr
    assert ("3 frames decoded; 1 decode errors" if explode else
            "4 frames decoded; 0 decode errors") in r.stderr


def test_gap_picture_allocation_limit(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    big = nal(1, header(idr=False, frame=3, poc=6).bytes())
    r = null_decode(run_cli, tmp_path,
                    [[good], [sps(width=256, height=16, refs=4), pps(), big],
                     [sps(), pps(), good]],
                    options=("-max_alloc", "1048576", "-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "Frame num gap 3 -1" in r.stderr
    assert "get_buffer() failed" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_mbaff_picture_timing(run_cli, tmp_path):
    stream = sps(frame_only=False, mbaff=True, vui=vui(False, False)) + pps()
    stream += sei(1, Bits().u(3, 4).u(0).u(0).bytes())
    b = header(frame_only=False)
    pcm(b, mbaff=True)
    pcm(b)
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32),
               ("-loglevel", "debug", "-err_detect", "explode"))
    assert "ct_type:0 pic_struct:3" in r.stderr

from test_r3_h264_packets import element


# ---- targeted: h264dec__decode_nal_units_and5 ----
# Exercise H.264 decoder state through ordinary ffmpeg command lines.
def decode_packets(run_cli, tmp_path, packets, *, params=None, width=16,
                   height=16, options=(), output_options=(), expected=None):
    src = tmp_path / "state.mkv"
    src.write_bytes(matroska(packets, params=params, width=width, height=height))
    dst = tmp_path / "state.yuv"
    output = ("-f", "null", "-") if expected is None else (
        "-map", "0:v:0", "-fps_mode", "passthrough", "-c:v", "rawvideo",
        "-threads", "1", "-f", "rawvideo", "-y", str(dst))
    result = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                     *options, "-i", str(src), *output_options, *output)
    assert result.exit_code == 0, result.stderr
    if expected is not None:
        assert dst.read_bytes() == expected, result.stderr
    return result


@pytest.mark.parametrize("reorder", [None, 0, 2])
@pytest.mark.parametrize("threads", [1, 3])
def test_container_sps_initializes_reorder_delay(run_cli, tmp_path, reorder, threads):
    params = (sps(vui=None if reorder is None else vui(False, False, reorder=reorder)), pps())
    result = decode_packets(run_cli, tmp_path, [[nal(5, pcm(header()).bytes())]],
                            params=params, options=("-threads", str(threads)),
                            expected=flat_frame())
    assert "1 frames decoded; 0 decode errors" in result.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_loop_flush_preserves_repeated_frames(run_cli, tmp_path, threads):
    packets = [[nal(5, pcm(header(), value=96).bytes())],
               [nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())]]
    result = decode_packets(run_cli, tmp_path, packets,
                            options=("-threads", str(threads), "-stream_loop", "1"),
                            expected=flat_frame(value=96)*4)
    assert "4 frames decoded; 0 decode errors" in result.stderr


def test_frame_thread_lookahead_waits_for_trailing_parameter_sets(run_cli, tmp_path):
    # Repeated parameter sets after a slice keep setup pending for this packet.
    good = nal(5, pcm(header()).bytes())
    result = decode_packets(run_cli, tmp_path,
                            [[good, sps(), pps()], [good]],
                            options=("-threads", "3", "-thread_type", "frame"),
                            expected=flat_frame()*2)
    assert "2 frames decoded; 0 decode errors" in result.stderr


def test_frame_thread_lookahead_nonfirst_slices(run_cli, tmp_path):
    slices = [nal(5, pcm(header(first=first)).bytes()) for first in (0, 1)]
    result = decode_packets(run_cli, tmp_path, [slices], params=(sps(width=2), pps()),
                            width=32, options=("-threads", "3", "-thread_type", "frame"),
                            expected=flat_frame(32, 16))
    assert "1 frames decoded; 0 decode errors" in result.stderr


def test_error_resilience_uses_real_reference_picture(run_cli, tmp_path):
    stream = sps()+pps()+nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame()*2,
                    ("-enable_er", "1", "-err_detect", "explode"))
    assert result.stderr == ""


def test_encoding_parameters_report_macroblocks(run_cli, tmp_path):
    b = header()
    for _ in range(6):
        pcm(b)
    result = decode_packets(run_cli, tmp_path, [[nal(5, b.bytes())]],
                            params=(sps(width=3, height=2), pps()), width=48, height=32,
                            options=("-export_side_data", "+venc_params"),
                            output_options=("-vf", "showinfo"))
    assert "1 frames decoded; 0 decode errors" in result.stderr
    assert "type 1; qp=26; 6 blocks;" in result.stderr


def test_max_alloc_rejects_slice_context_initialization(run_cli, tmp_path):
    src = tmp_path / "limit.mkv"
    src.write_bytes(matroska([[nal(5, pcm(header()).bytes())]]))
    result = run_cli("-hide_banner", "-loglevel", "debug", "-max_alloc", "1048576",
                     "-threads", "64", "-thread_type", "slice", "-i", str(src),
                     "-f", "null", "-")
    assert result.exit_code > 0, result.stderr
    assert "Cannot allocate memory" in result.stderr, result.stderr


@pytest.mark.parametrize("chunks", [False, True])
def test_sps_resize_with_delayed_pictures(run_cli, tmp_path, chunks):
    params = (sps(vui=vui(False, False, reorder=2)), pps())
    good = nal(5, pcm(header()).bytes())
    following = nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    b = header(idr=False, frame=2, poc=4)
    pcm(pcm(b))
    wider = nal(1, b.bytes())
    result = decode_packets(run_cli, tmp_path,
                            [[good], [following], [sps(width=2), pps(), wider]],
                            params=params, options=("-flags2", "+chunks") if chunks else ())
    assert "Reinit context to 32x16" in result.stderr
    assert "3 frames decoded; 0 decode errors" in result.stderr


def test_redundant_slice_after_frame_thread_setup(run_cli, tmp_path):
    good = nal(5, pcm(header(redundant=True)).bytes())
    b = header(first=1, redundant=True)
    prefix = Bits().ue(1).ue(2).ue(0).u(0, 4).ue(0).u(0, 4).s
    b.s = b.s[:len(prefix)] + Bits().ue(1).s + b.s[len(prefix)+1:]
    redundant = nal(5, pcm(b, value=0).bytes())
    result = decode_packets(run_cli, tmp_path, [[good, redundant]],
                            params=(sps(), pps(redundant=True)),
                            options=("-threads", "3", "-thread_type", "frame"),
                            expected=flat_frame())
    assert "1 frames decoded; 0 decode errors" in result.stderr


def test_frame_thread_first_slice_starts_after_macroblock_zero(run_cli, tmp_path):
    partial = nal(5, pcm(header(first=1)).bytes())
    result = decode_packets(run_cli, tmp_path, [[partial]],
                            params=(sps(width=2), pps()), width=32,
                            options=("-threads", "3", "-thread_type", "frame"))
    assert "concealing 1 DC, 1 AC, 1 MV errors in I frame" in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


def ebml_header(ident, size):
    width = next(n for n in range(1, 9) if size < (1 << (7*n))-1)
    return bytes.fromhex(ident) + ((1 << (7*width)) | size).to_bytes(width, "big")


@pytest.mark.parametrize("explode", [False, True])
def test_frame_thread_rejects_oversized_vcl_reader(run_cli, tmp_path, explode):
    # The splitter removes trailing zero *bits* but retains the byte count.
    # A sparse file reaches init_get_bits8's INT_MAX/8 guard without building
    # a 256 MiB Python bytes object or requiring an enormous decoded image.
    good = nal(5, pcm(header()).bytes())[4:]
    # Stay below Matroska's 256 MiB binary-element limit while exceeding
    # init_get_bits' INT_MAX minus input-padding limit.
    nal_size = (1 << 28) - 16
    payload_size = 4 + nal_size
    block_prefix = b"\x81\x00\x00\x80" + nal_size.to_bytes(4, "big") + good
    block_header = ebml_header("a3", 4 + payload_size)
    small = matroska([[nal(5, pcm(header()).bytes())]])
    # Retain the EBML, Segment info and track records; replace the cluster.
    cluster_at = small.index(bytes.fromhex("1f43b675"))
    segment_at = small.index(bytes.fromhex("18538067"))
    segment_size_width = (8 - small[segment_at+4].bit_length()) + 1
    segment_contents = small[segment_at+4+segment_size_width:cluster_at]
    timestamp = element("e7", b"\x00")
    cluster_size = len(timestamp) + len(block_header) + 4 + payload_size
    cluster_header = ebml_header("1f43b675", cluster_size)
    prefix = (small[:segment_at] + ebml_header("18538067", len(segment_contents)
              + len(cluster_header) + cluster_size) + segment_contents
              + cluster_header + timestamp + block_header + block_prefix)
    src = tmp_path / "oversized.mkv"
    with src.open("wb") as f:
        f.write(prefix)
        f.truncate(len(prefix) + nal_size - len(good))
    result = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "2",
                     "-thread_type", "frame", "-err_detect", "explode" if explode else "0",
                     "-i", str(src), "-f", "null", "-", timeout=90)
    assert "Invalid zero-sized VCL NAL unit" in result.stderr, result.stderr
    if explode:
        assert result.exit_code > 0, result.stderr
        assert "Invalid data found when processing input" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert "1 frames decoded; 0 decode errors" in result.stderr


def test_reference_reset_retains_error_concealment_reference(run_cli, tmp_path):
    stream = sps()+pps()+nal(5, pcm(header()).bytes())
    marking = Bits().ue(5).ue(0).s
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=2,
                            marking=marking).ue(1).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame()*2,
                    ("-threads", "3", "-thread_type", "frame", "-enable_er", "1",
                     "-debug", "mmco", "-loglevel", "debug"))
    assert "mmco:5" in result.stderr
    assert "2 frames decoded; 0 decode errors" in result.stderr


def test_resize_after_unmatched_fields_removes_current_delayed_picture(run_cli, tmp_path):
    params = (sps(frame_only=False, vui=vui(False, False, reorder=2)), pps())
    full = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    packets = [[full]]
    for frame in (1, 2, 3):
        packets.append([nal(1, pcm(header(idr=False, frame=frame, poc=2*frame,
                                          frame_only=False, field=0)).bytes())])
    b = header(idr=False, frame=4, poc=8, frame_only=False)
    for _ in range(4):
        pcm(b)
    packets.append([sps(width=2, frame_only=False), pps(), nal(1, b.bytes())])
    result = decode_packets(run_cli, tmp_path, packets, params=params, height=32)
    assert "Reinit context to 32x32" in result.stderr
    assert "0 decode errors" in result.stderr


def test_invalid_idr_before_frame_gap_retains_concealment_picture(run_cli, tmp_path):
    good = nal(5, pcm(pcm(header())).bytes())
    invalid = nal(5, header(kind=0, frame=1, poc=2).ue(1).bytes())
    last = nal(1, header(kind=0, idr=False, frame=2, poc=4).ue(2).bytes())
    result = decode_packets(run_cli, tmp_path, [[good], [invalid, last]],
                            params=(sps(width=2), pps()), width=32,
                            options=("-enable_er", "1"))
    assert "A non-intra slice in an IDR NAL unit" in result.stderr
    assert "Frame num gap 2 0" in result.stderr
    assert "2 frames decoded; 0 decode errors" in result.stderr

from test_r1_h264_motion import inter_mb
from test_r1_h264_residual import cavlc, samples_expected


# ---- targeted: h264_cavlc__ff_h264_decode_mb_cavlc_and2 ----
# CAVLC branches exercised through Annex B input and the ffmpeg CLI.
def test_si_zero_macroblock_type(run_cli, tmp_path):
    # Zero SI mb_type skips the decrement and uses intra4x4 prediction.
    b = header(kind=4, fixed=True).ue(0).u(65535, 16).ue(0).ue(3)
    r = decode(run_cli, tmp_path, sps()+pps()+nal(5, b.bytes()),
               flat_frame(), ("-err_detect", "explode"))
    assert r.stderr == ""


def test_si_intra16_zero_residual(run_cli, tmp_path):
    # SI mb_type 4 is remapped to I16x16 DC (type 3).
    b = header(kind=4, fixed=True).ue(4).ue(0).se(0)
    cavlc(b, {})
    r = decode(run_cli, tmp_path, sps()+pps()+nal(5, b.bytes()),
               flat_frame(), ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("mb_type", [0, 1, 2])
def test_p_prediction_rectangles(run_cli, tmp_path, mb_type):
    stream = sps()+pps()+nal(5, pcm(header()).bytes())
    b = header(kind=0, idr=False, frame=1, poc=2)
    inter_mb(b, 0, mb_type, mv=(1, -3))
    stream += nal(1, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
def test_intra16_444_empty_ac(run_cli, tmp_path, depth):
    b = header(qp_delta=-26-6*(depth-8)).ue(3).se(0)
    for _ in range(3):
        cavlc(b, {0: 2})
    stream = sps(chroma=3, depth=depth, bypass=True, profile=244)+pps()
    stream += nal(5, b.bytes())
    expected = samples_expected({0: 2}, depth, chroma=3)
    plane = 256*(1 if depth == 8 else 2)
    r = decode(run_cli, tmp_path, stream, expected[:plane]*3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma", [1, 3])
def test_intra8_empty_coded_block_pattern(run_cli, tmp_path, chroma):
    b = header().ue(0).u(1).u(15, 4)
    if chroma == 1:
        b.ue(0)
    b.ue(3 if chroma == 1 else 1)
    stream = sps(chroma=chroma)+pps(transform=True)+nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(chroma=chroma),
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("bad_plane", [0, 1, 2])
def test_444_intra8_invalid_level_prefix(run_cli, tmp_path, depth, bad_plane):
    stream = sps(chroma=3, depth=depth)+pps(transform=True)
    stream += nal(5, pcm(header(), chroma=3, depth=depth).bytes())
    b = header(idr=False, frame=1, poc=2).ue(0).u(1).u(15, 4)
    b.ue(10).se(0)  # Gray/4:4:4 intra CBP=1.
    for _ in range(bad_plane):
        for _ in range(4):
            cavlc(b, {})
    b.u(5, 6)  # coeff_token: total_coeff=1, trailing_ones=0, nC=0.
    b.s += "0"*29+"1"  # Prefix 29 exceeds the decoder's limit of 28.
    stream += nal(1, b.bytes())+nal(9, b"\xf0", ref=0)
    stream += nal(5, pcm(header(frame=2), chroma=3, depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream,
               flat_frame(chroma=3, depth=depth)*2,
               ("-err_detect", "explode"))
    assert "Invalid level prefix" in r.stderr
    assert "error while decoding MB 0 0" in r.stderr

from test_r4_h264_film_grain import grain


# ---- targeted: h264_slice__ff_h264_get_slice_type_and9 ----
# Exercise H.264 slice state through ordinary ffmpeg decode commands.
@pytest.mark.parametrize("skip,count", [("noref", 3), ("bidir", 2)])
def test_reference_b_picture_skip_policy(run_cli, tmp_path, skip, count):
    stream = sps(refs=4) + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=2).ue(1).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame() * count,
               ("-skip_frame", skip, "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("threads", [1, 3])
def test_idrs_sharing_a_container_packet(run_cli, tmp_path, threads):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good, good], [good]],
                   options=("-threads", str(threads), "-thread_type", "slice"))
    assert r.exit_code == 0, r.stderr
    assert "Broken frame packetizing" in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("spatial", [False, True])
def test_filter_caches_for_intra_and_inter_b_macroblocks(run_cli, tmp_path, spatial):
    width, height = 3, 2
    stream = sps(width=width, height=height) + pps(bipred=2)
    b = header(deblock=0)
    for _ in range(width * height):
        pcm(b)
    stream += nal(5, b.bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4,
                           deblock=0).ue(width * height).bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0,
               spatial=spatial, deblock=0)
    # Alternating intra PCM and direct macroblocks exercises both filter lists.
    for mb in range(width * height):
        if mb % 2 == 0:
            pcm(b, kind=1)
        else:
            b.ue(0).ue(0).ue(0)  # skip_run=0, B_Direct_16x16, CBP=0
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 32) * 3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("field", [False, True])
def test_mbaff_skip_pairs_predict_neighbor_field_flag(run_cli, tmp_path, field):
    width, height = 3, 3
    stream = sps(width=width, height=height, frame_only=False, mbaff=True) + pps()
    b = header(frame_only=False)
    for _ in range(width * height):
        b.u(0)
        pcm(pcm(b))
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=2, frame_only=False)
    skipped = 0
    for pair in range(width * height):
        if pair % width == 1:
            skipped += 2
            continue
        b.ue(skipped).u(field).ue(30).align()
        skipped = 0
        for _ in range(384):
            b.u(128, 8)
        pcm(b, kind=0)
    if skipped:
        b.ue(skipped)
    stream += nal(1, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 96) * 2,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("first_parity", [0, 1])
def test_slice_threads_decode_both_fields_in_one_packet(run_cli, tmp_path, first_parity):
    params = (sps(width=3, height=2, frame_only=False), pps())
    b = header(frame_only=False, deblock=0)
    for _ in range(12):
        pcm(b)
    good = nal(5, b.bytes())
    pair = []
    for parity in (first_parity, first_parity ^ 1):
        for first in (0, 3):
            b = header(idr=False, frame=1, poc=2 + parity, frame_only=False,
                       field=parity, first=first, deblock=0)
            for _ in range(3):
                pcm(b)
            pair.append(nal(1, b.bytes()))
    r = packet_cli(run_cli, tmp_path, [[good], pair], params=params,
                   width=48, height=64, options=("-threads", "3",
                   "-thread_type", "slice", "-enable_er", "0"))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_nonzero_slice_start_with_error_resilience(run_cli, tmp_path):
    stream = sps(width=2, height=2) + pps()
    for first in (0, 2):
        b = header(first=first, deblock=0)
        pcm(pcm(b))
        stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32),
               ("-enable_er", "1", "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("keep", [1, 2, 4])
def test_truncated_cabac_skip_run_recovers_with_workaround(run_cli, tmp_path, keep):
    width = height = 8
    b = header()
    for _ in range(width * height):
        pcm(b)
    good = nal(5, b.bytes())
    c = Cabac(0)
    for mb in range(width * height):
        c.bin(11, 1)
        if mb != width * height - 1:
            c.terminate(0)
    b = header(kind=0, idr=False, frame=1, poc=2, cabac=True)
    while len(b.s) % 8:
        b.u(1)
    prefix = b.bytes(stop=False)
    payload = cabac_slice(header(kind=0, idr=False, frame=1, poc=2, cabac=True), c)
    bad = nal(1, payload[:len(prefix) + keep])
    r = packet_cli(run_cli, tmp_path, [[good], [pps(cabac=True), bad], [pps(), good]],
                   params=(sps(width=width, height=height), pps()), width=128,
                   height=128, options=("-bug", "trunc"))
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr
    assert "bytestream overread" not in r.stderr


@pytest.mark.parametrize("structure", ["frame", "fields"])
def test_invalid_reference_marking_at_packet_picture_boundary(run_cli, tmp_path, structure):
    interlaced = structure == "fields"
    params = (sps(frame_only=not interlaced, refs=4), pps())
    b = header(frame_only=not interlaced)
    for _ in range(2 if interlaced else 1):
        pcm(b)
    good = nal(5, b.bytes())
    # Removing a nonexistent short reference fails when the first picture ends.
    marking = Bits().ue(1).ue(7).ue(0).s
    first = nal(1, pcm(header(idr=False, frame=1, poc=2,
                    frame_only=not interlaced, field=0 if interlaced else None,
                    marking=marking)).bytes())
    second = nal(1 if interlaced else 5, pcm(header(idr=not interlaced,
                    frame=1, poc=3 if interlaced else 2, frame_only=not interlaced,
                    field=1 if interlaced else None)).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [first, second], [good]],
                   params=params, height=32 if interlaced else 16)
    assert r.exit_code == 0, r.stderr
    assert "mmco: unref short failure" in r.stderr
    assert "decode_slice_header error" in r.stderr


@pytest.mark.parametrize("first", [1 << 31, (1 << 31) + 1, (1 << 32) - 2])
def test_mbaff_first_macroblock_shift_wrap_is_rejected(run_cli, tmp_path, first):
    params = (sps(frame_only=False, mbaff=True), pps())
    good = nal(5, pcm(pcm(header(frame_only=False).u(0))).bytes())
    bad = nal(1, header(idr=False, frame=1, poc=2, frame_only=False,
                       first=first).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [bad], [good]],
                   params=params, height=32)
    assert r.exit_code == 0, r.stderr
    assert "first_mb_in_slice overflow" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("options", [(), ("-skip_idct", "all"),
                         ("-export_side_data", "+film_grain")])
def test_film_grain_and_cancel_message(run_cli, tmp_path, options):
    stream = sps() + pps() + grain(0) + nal(5, pcm(header()).bytes())
    stream += sei(19, Bits().u(1).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame() * 2, options)
    assert r.stderr == ""


def test_simple_progressive_intra_border_backup(run_cli, tmp_path):
    stream = sps(width=2, height=2) + pps()
    b = header(deblock=0)
    for _ in range(4):
        b.ue(0)
        b.s += "1" * 16
        b.ue(0).ue(3)
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32),
               ("-err_detect", "explode"))
    assert r.stderr == ""


def test_metadata_only_decode_with_film_grain(run_cli, tmp_path):
    src = tmp_path / "metadata.264"
    src.write_bytes(sps() + pps() + grain(0) + nal(5, pcm(header()).bytes()))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                "-skip_idct", "all", "-skip_pred", "all", "-err_detect", "0",
                "-f", "h264", "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("direction", [1, 2])
def test_b_macroblocks_clear_the_unused_motion_list(run_cli, tmp_path, direction):
    stream = sps(width=2, height=2) + pps(bipred=2)
    b = header(deblock=0)
    for _ in range(4):
        pcm(b)
    stream += nal(5, b.bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4,
                           deblock=0).ue(4).bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0, deblock=0)
    for _ in range(4):
        inter_mb(b, 1, direction)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 32) * 3,
               ("-err_detect", "explode"))
    assert r.stderr == ""


def test_user_allocation_limit_rejects_large_picture_and_recovers(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    b = header()
    for _ in range(256 * 16):
        b.ue(3).ue(0).se(0)
        cavlc(b, {})
    src = tmp_path / "allocation-limit.mkv"
    src.write_bytes(matroska([[good], [sps(width=256, height=16), pps(),
                            nal(5, b.bytes())], [sps(), pps(), good]]))
    r = run_cli("-hide_banner", "-loglevel", "debug", "-max_alloc", "1048576",
                "-threads", "1", "-err_detect", "explode", "-i", str(src),
                "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "get_buffer() failed" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_frame_thread_packet_with_a_third_field_is_rejected(run_cli, tmp_path):
    params = (sps(frame_only=False), pps())
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    fields = [nal(1, pcm(header(idr=False, frame=1, poc=2 + parity,
                              frame_only=False, field=parity)).bytes())
              for parity in (0, 1, 0)]
    r = packet_cli(run_cli, tmp_path, [[good], fields, [good]], params=params,
                   height=32, options=("-threads", "3", "-thread_type", "frame"))
    assert r.exit_code == 0, r.stderr
    assert "decode_slice_header error" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("threads", [1, 3])
def test_reference_and_reorder_buffers_at_supported_limits(run_cli, tmp_path, threads):
    stream = sps(poc_type=2, refs=16, vui=vui(False, False, reorder=15)) + pps()
    for frame in range(40):
        stream += nal(5 if frame == 0 else 1,
                      pcm(header(idr=frame == 0, frame=frame,
                                 poc_type=2)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame() * 40,
               ("-threads", str(threads), "-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("depth", [11, 13])
def test_unsupported_pixel_depth_stops_at_pps_and_recovers(run_cli, tmp_path, depth):
    good = nal(5, pcm(header()).bytes())
    r = packet_cli(run_cli, tmp_path, [[good], [sps(depth=depth), pps(), good],
                                     [sps(), pps(), good]])
    assert r.exit_code == 0, r.stderr
    assert f"Unimplemented luma bit depth={depth}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr

import os
import re
import resource
import subprocess


# ---- targeted: h264_slice__ff_h264_update_thread_context_and6 ----
# Exercise H.264 state transfers and allocation limits through the ffmpeg CLI.
def colour_vui(matrix):
    b = Bits().u(0).u(0).u(1).u(5, 3).u(0).u(1)
    b.u(1, 8).u(1, 8).u(matrix, 8).u(0).u(0).u(0).u(0).u(0).u(0)
    return b.s


def test_frame_threads_transfer_references_and_matrix_changes(run_cli, tmp_path):
    stream = b""
    for matrix in (1, 6, 1):
        stream += sps(refs=4, vui=colour_vui(matrix)) + pps(bipred=2)
        stream += sei(4, b"\xb4\x00\x50\x00\x01\x23\x45\x67")
        stream += nal(5, pcm(header(long_idr=True)).bytes())
        stream += nal(1, pcm(header(idr=False, frame=1, poc=4)).bytes())
        stream += nal(1, header(kind=1, idr=False, frame=2, poc=2,
                               ref=0, spatial=False).ue(1).bytes(), ref=0)
    src = tmp_path / "matrices.264"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "3",
                "-thread_type", "frame", "-f", "h264", "-i", str(src),
                "-vf", "showinfo", "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "9 frames decoded; 0 decode errors" in r.stderr
    assert "color_space:bt709" in r.stderr
    assert "color_space:smpte170m" in r.stderr


@pytest.mark.parametrize("depth", [8, 10])
def test_missing_initial_references_are_filled_with_gray(run_cli, tmp_path, depth):
    stream = sps(depth=depth, refs=4) + pps()
    stream += nal(1, header(kind=0, idr=False, frame=4, poc=8).ue(1).bytes())
    stream += nal(1, pcm(header(idr=False, frame=5, poc=10), depth=depth).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(depth=depth) * 2,
               ("-flags2", "+showall", "-skip_gray", "0", "-loglevel", "debug"))
    assert "Frame num gap 4 0" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("width,height,metadata", [(256, 16, False), (256, 64, True)])
def test_large_picture_allocation_failure_preserves_small_frames(run_cli, tmp_path,
                                                               width, height, metadata):
    good = nal(5, pcm(header()).bytes())
    # The metadata-only case needs only a valid slice header; pixel decoding
    # is disabled by the user's decoder options.
    big = nal(5, header().bytes())
    src = tmp_path / "limited.mkv"
    src.write_bytes(matroska([[good], [sps(width=width, height=height), pps(), big],
                             [sps(), pps(), good]]))
    options = ("-skip_idct", "all", "-skip_pred", "all") if metadata else ()
    r = run_cli("-hide_banner", "-loglevel", "debug", "-max_alloc", "1048576",
                "-threads", "1", *options, "-err_detect", "0" if metadata else "explode",
                "-i", str(src), "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
    assert "get_buffer() failed" in r.stderr


@pytest.mark.parametrize("mode", ["grain", "frame", "metadata", "scratch", "small", "fine", "userdata", "flags"])
def test_decoder_under_memory_limits(run_cli, tmp_path, mode):
    """Use real OS allocation limits, including failures after startup succeeds."""
    width, height = ((1024, 1) if mode == "scratch" else
                     (1, 1) if mode in ("small", "fine", "userdata", "flags") else (128, 64))
    params = (sps(width=width, height=height, refs=16 if mode == "flags" else 4), pps())
    b = header()
    # I16x16 DC macroblocks, zero coefficients, keep the input tiny.
    for _ in range(width * height):
        b.ue(3).ue(0).se(0).u(1)
    picture = nal(5, b.bytes())
    units = [picture]
    if mode == "grain":
        units.insert(0, grain(0))
    elif mode in ("small", "fine"):
        units.insert(0, sei(4, b"\xb4\x00\x50\x00\x01\x23\x45\x67"))
    elif mode == "userdata":
        units = [sei(5, bytes(range(16)) + b"coverage" * 8)] * 64 + units
    src = tmp_path / "memory.mkv"
    packets = ([[picture], units[:-1]] * 4 if mode == "userdata" else [units] * 4)
    if mode == "flags":
        packets = [[nal(5 if frame == 0 else 1,
                        header(idr=frame == 0, frame=frame, poc=2*frame)
                        .ue(3).ue(0).se(0).u(1).bytes())] for frame in range(12)]
    src.write_bytes(matroska(packets, params=params,
                            width=width * 16, height=height * 16))
    threads = "3" if mode in ("frame", "small", "fine", "userdata", "flags") else "1"
    opts = ["-skip_pred", "all", "-skip_idct", "all"] if mode == "metadata" else []
    command = [str(run_cli.binary), "-hide_banner", "-loglevel", "debug",
               "-threads", threads, "-thread_type", "frame", *opts,
               "-err_detect", "0", "-i", str(src), "-filter_threads", "1",
               "-threads", "1", "-f", "null", "-"]
    limits = list(range(4 << 20, 32 << 20, 64 << 10))
    limits += list(range(32 << 20, 129 << 20, 1 << 20))
    if mode in ("fine", "userdata"):
        limits = list(range(9 << 20, 11 << 20, 4 << 10))
        if mode == "userdata":
            limits += list(range(20 << 20, 32 << 20, 16 << 10))
        limits += [128 << 20]
    if mode == "flags":
        limits = list(range(18 << 20, 24 << 20, 4 << 10)) + [128 << 20]
    # Avoid large glibc arenas hiding small allocation failures. Mapping
    # allocations separately also lets the fine sweep distinguish pool objects.
    env = dict(os.environ, MALLOC_ARENA_MAX="1", MALLOC_MMAP_THRESHOLD_="1")
    expected = "4 frames decoded; 0 decode errors"
    if mode == "userdata":
        expected = "4 frames decoded; 4 decode errors"
    elif mode == "flags":
        expected = "12 frames decoded; 0 decode errors"
    allocation_error = re.compile(
        r"\[h264 @[^\n]*(?:Could not allocate memory|(?:thread_)?get_buffer\(\) failed)"
        r"|Error submitting packet to decoder: Cannot allocate memory"
    )
    successes = failures = 0
    diagnostics = set()
    for limit in limits:
        def set_limit():
            resource.setrlimit(resource.RLIMIT_DATA, (limit, resource.RLIM_INFINITY))
            if mode in ("fine", "userdata", "flags"):
                resource.setrlimit(resource.RLIMIT_STACK, (1 << 20, resource.RLIM_INFINITY))
        try:
            result = subprocess.run(command, preexec_fn=set_limit, env=env,
                                    capture_output=True, text=True,
                                    timeout=0.5 if mode in ("fine", "userdata", "flags") else 2)
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0 and expected in result.stderr:
            successes += 1
        if allocation_error.search(result.stderr):
            failures += 1
        diagnostics.update(str(limit) + " " + re.sub(r"0x[0-9a-f]+", "PTR", line)
                           for line in result.stderr.splitlines()
                           if "failed" in line or "allocate" in line or "decode errors" in line)
    (tmp_path / "memory-diagnostics.txt").write_text("\n".join(sorted(diagnostics)))
    assert successes, (mode, diagnostics)
    assert failures, (mode, diagnostics)

# ---- targeted: h264dec__ff_h264_draw_horiz_band_and6 ----
# Exercise decoder state transitions through the ffmpeg command line.
def run_packets(run_cli, tmp_path, packets, *, params=None, width=16, height=16,
                options=()):
    src = tmp_path / "state.mkv"
    src.write_bytes(matroska(packets, params=params, width=width, height=height))
    return run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                   *options, "-i", str(src), "-filter_threads", "1",
                   "-threads", "1", "-f", "null", "-")


@pytest.mark.parametrize("chunks", [False, True])
def test_end_sequence_drains_delayed_picture(run_cli, tmp_path, chunks):
    good = nal(5, pcm(header()).bytes())
    r = run_packets(run_cli, tmp_path, [[good], [nal(10, b"\x80", ref=0)]],
                    params=(sps(vui=vui(False, False, reorder=2)), pps()),
                    options=("-flags2", "+chunks") if chunks else ())
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


def test_unrecovered_predictive_pictures_wait_for_idr(run_cli, tmp_path):
    packets = [[nal(1, pcm(header(kind=0, idr=False, frame=f, poc=2*f),
                          kind=0).bytes())] for f in range(3)]
    packets.append([nal(5, pcm(header()).bytes())])
    r = run_packets(run_cli, tmp_path, packets, params=(sps(refs=4), pps()),
                    options=("-enable_er", "0"))
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr
    assert "Missing reference picture, default is 0" in r.stderr


def test_metadata_only_decode_skips_pixel_reconstruction(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    r = run_packets(run_cli, tmp_path, [[good]],
                    options=("-skip_pred", "all", "-skip_idct", "all", "-err_detect", "0"))
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


def test_chunk_parameter_packet_before_first_picture(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    r = run_packets(run_cli, tmp_path, [[sps(), pps()], [good]],
                    options=("-flags2", "+chunks"))
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


def test_unrecovered_picture_at_eof_is_discarded(run_cli, tmp_path):
    picture = nal(1, pcm(header(kind=0, idr=False), kind=0).bytes())
    r = run_packets(run_cli, tmp_path, [[picture]],
                    params=(sps(vui=vui(False, False, reorder=2)), pps()),
                    options=("-enable_er", "0"))
    assert r.exit_code == 0, r.stderr
    assert "0 frames decoded; 0 decode errors" in r.stderr
    assert "Output file is empty" in r.stderr


def test_non_slice_packet_between_complementary_fields(run_cli, tmp_path):
    fields = [nal(5 if parity == 0 else 1,
                  pcm(header(idr=parity == 0, frame_only=False,
                             field=parity, poc=parity)).bytes())
              for parity in (0, 1)]
    r = run_packets(run_cli, tmp_path, [[fields[0]], [nal(9, b"\xf0", ref=0)],
                                      [fields[1]]],
                    params=(sps(frame_only=False), pps()), height=32)
    assert r.exit_code == 0, r.stderr
    assert "no frame!" in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("parity", [0, 1])
def test_conceal_idr_after_an_unpaired_reference_field(run_cli, tmp_path, parity):
    field = nal(5, pcm(header(frame_only=False, field=parity, poc=parity)).bytes())
    b = header(frame_only=False)
    pcm(b)
    b.ue(31)
    bad = nal(5, b.bytes())
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    r = run_packets(run_cli, tmp_path, [[field], [bad], [good]],
                    params=(sps(frame_only=False), pps()), height=32,
                    options=("-enable_er", "1", "-flags", "+output_corrupt"))
    assert r.exit_code == 0, r.stderr
    assert "concealing" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr
    assert "Reference invalid" in r.stderr


def test_chunked_b_slice_with_invalid_reference_reordering(run_cli, tmp_path):
    pictures = []
    for frame, poc in ((0, 0), (1, 4)):
        b = header(idr=frame == 0, frame=frame, poc=poc)
        for _ in range(4):
            pcm(b)
        pictures.append(nal(5 if frame == 0 else 1, b.bytes()))
    first = nal(1, pcm(header(kind=1, idr=False, frame=2, poc=2, ref=0),
                       kind=1).bytes(), ref=0)
    # The first modification removes a missing long-term reference. The
    # second fails before build_ref_list can substitute the default reference.
    reorder = Bits().ue(2).ue(15).ue(0).ue(16).ue(3).s
    bad = nal(1, header(kind=1, idr=False, frame=2, poc=2, first=1,
                        ref=0, reorder=reorder).bytes(), ref=0)
    r = run_packets(run_cli, tmp_path, [[pictures[0]], [pictures[1]],
                                      [first], [bad], [pictures[0]]],
                    params=(sps(width=2, height=2), pps(refs=2)), width=32, height=32,
                    options=("-flags2", "+chunks", "-enable_er", "1"))
    assert r.exit_code == 0, r.stderr
    assert "reference picture missing during reorder" in r.stderr
    assert "abs_diff_pic_num overflow" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("initial_reference", [False, True])
def test_damaged_picture_concealment(run_cli, tmp_path, initial_reference):
    b = header()
    for _ in range(4):
        pcm(b)
    good = nal(5, b.bytes())
    b = header(kind=0 if initial_reference else 2,
               idr=not initial_reference, frame=int(initial_reference),
               poc=2*int(initial_reference))
    pcm(b, kind=0 if initial_reference else 2)
    if initial_reference:
        b.ue(0)
    b.ue(31)  # Invalid MB type after the first reconstructed MB.
    bad = nal(1 if initial_reference else 5, b.bytes())
    packets = ([[good]] if initial_reference else []) + [[bad], [good]]
    r = run_packets(run_cli, tmp_path, packets, params=(sps(width=2, height=2), pps()),
                    width=32, height=32, options=("-enable_er", "1", "-flags", "+output_corrupt"))
    assert r.exit_code == 0, r.stderr
    assert "concealing" in r.stderr
    assert f"{len(packets)} frames decoded; 0 decode errors" in r.stderr


def test_encoder_parameter_export_under_memory_limits(run_cli, tmp_path):
    """Use an ordinary OS data limit, including a successful control run."""
    width, height = 128, 64
    b = header()
    for _ in range(width * height):
        b.ue(3).ue(0).se(0).u(1)
    picture = nal(5, b.bytes())
    src = tmp_path / "export.mkv"
    src.write_bytes(matroska([[picture]] * 4,
                            params=(sps(width=width, height=height), pps()),
                            width=width * 16, height=height * 16))
    command = [str(run_cli.binary), "-hide_banner", "-loglevel", "debug",
               "-threads", "1", "-export_side_data", "+venc_params",
               "-i", str(src), "-filter_threads", "1", "-threads", "1",
               "-f", "null", "-"]
    env = dict(os.environ, MALLOC_ARENA_MAX="1", MALLOC_MMAP_THRESHOLD_="1")
    successes = failures = 0
    diagnostics = []
    for limit in [*range(10 << 20, 20 << 20, 256 << 10), 128 << 20]:
        def set_limit():
            resource.setrlimit(resource.RLIMIT_DATA, (limit, resource.RLIM_INFINITY))
        try:
            r = subprocess.run(command, env=env, preexec_fn=set_limit,
                               capture_output=True, text=True, timeout=2)
        except subprocess.TimeoutExpired:
            continue
        successes += r.returncode == 0 and "4 frames decoded; 0 decode errors" in r.stderr
        failures += "Could not allocate memory" in r.stderr
        diagnostics.append(f"{limit}: exit={r.returncode}")
        diagnostics.extend(f"{limit}: {line}" for line in r.stderr.splitlines()
                           if any(word in line.lower() for word in
                                  ("alloc", "error", "failed", "decode errors")))
    (tmp_path / "allocation-diagnostics.txt").write_text("\n".join(diagnostics))
    assert successes, diagnostics
    assert failures, diagnostics

# ---- targeted: h264_refs__ff_h264_build_ref_list_and9 ----
# Reference-list and marking regressions exercised through the ffmpeg CLI.
def marking(*operations):
    b = Bits()
    for opcode, *args in operations:
        b.ue(opcode)
        for arg in args:
            b.ue(arg)
    return b.ue(0).s


def run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, packets, *, params=None, height=16, options=()):
    src = tmp_path / "references.mkv"
    src.write_bytes(matroska(packets, params=params, height=height))
    return run_cli("-hide_banner", "-loglevel", "debug", "-debug", "mmco",
                   "-threads", "1", *options, "-i", str(src),
                   "-filter_threads", "1", "-threads", "1", "-f", "null", "-")


@pytest.mark.parametrize("op", [4, 7, 31])
def test_illegal_reordering_is_rejected_before_list_build(run_cli, tmp_path, op):
    good = nal(5, pcm(header()).bytes())
    bad = nal(1, header(kind=0, idr=False, frame=1, poc=2,
                        reorder=Bits().ue(op).ue(0).ue(3).s).ue(1).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[good], [bad], [good]])
    assert r.exit_code == 0, r.stderr
    assert f"illegal modification_of_pic_nums_idc {op}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_reordering_moves_existing_reference_past_a_cleared_slot(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    # First clear a missing long ref, then insert the real short ref ahead
    # of that empty entry. Three active entries exercise duplicate removal.
    reorder = Bits().ue(2).ue(3).ue(0).ue(0).ue(3).s
    pred = nal(1, header(kind=0, idr=False, frame=1, poc=2,
                         reorder=reorder).ue(1).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[good], [pred], [good]],
                    params=(sps(refs=4), pps(refs=3)))
    assert r.exit_code == 0, r.stderr
    assert "reference picture missing during reorder" in r.stderr
    assert "Missing reference picture, default is 65536" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("first_parity", [0, 1])
def test_partial_long_reference_survives_unmarking_one_field(run_cli, tmp_path, first_parity):
    stream = sps(frame_only=False, refs=4) + pps()
    # Both fields of frame 0 are long-term reference 0.
    stream += nal(5, pcm(header(frame_only=False, field=first_parity,
                                poc=first_parity, long_idr=True)).bytes())
    stream += nal(1, pcm(header(idr=False, frame_only=False, field=first_parity ^ 1,
                                poc=first_parity ^ 1, marking=marking((6, 0)))).bytes())
    for parity in (first_parity, first_parity ^ 1):
        stream += nal(1, pcm(header(idr=False, frame=1, poc=2+parity,
                                    frame_only=False, field=parity,
                                    marking=marking((2, 1)))).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*2,
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "mmco:2 0 1" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("first_parity", [0, 1])
def test_sliding_window_on_complementary_reference_fields(run_cli, tmp_path, first_parity):
    stream = sps(frame_only=False, refs=1) + pps()
    for frame in range(3):
        for parity in (first_parity, first_parity ^ 1):
            idr = frame == 0 and parity == first_parity
            stream += nal(5 if idr else 1,
                          pcm(header(idr=idr, frame=frame, poc=2*frame+parity,
                                     frame_only=False, field=parity)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*3,
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "mmco:1" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


def test_full_mmco_array_without_end_opcode(run_cli, tmp_path):
    # H264_MAX_MMCO_COUNT is 67. All entries are legal max-long-index
    # commands; omitting END exhausts the parser loop instead of breaking.
    commands = Bits()
    for _ in range(67):
        commands.ue(4).ue(16)
    stream = sps(refs=4) + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2,
                                marking=commands.s)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2,
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "mmco:4 0 16" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("opcode,arg,fields", [(6, 64, False), (2, 16, False),
                                             (6, 16, True), (3, 16, False)])
def test_illegal_long_reference_argument_recovers_at_idr(run_cli, tmp_path, opcode, arg, fields):
    good_header = header(frame_only=not fields)
    pcm(good_header)
    if fields:
        pcm(good_header)
    good = nal(5, good_header.bytes())
    args = (opcode, 0, arg) if opcode == 3 else (opcode, arg)
    bad = nal(1, header(idr=False, frame=1, poc=2, frame_only=not fields,
                        field=0 if fields else None, marking=marking(args)).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[good], [bad], [good]],
                    params=(sps(frame_only=not fields), pps()), height=32 if fields else 16,
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert f"illegal long ref in memory management control operation {opcode}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_repeated_idr_resets_keep_error_concealment_reference(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[good], [good], [good]])
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("first_parity", [0, 1])
def test_sliding_window_after_first_field_unmarks_itself(run_cli, tmp_path, first_parity):
    stream = sps(frame_only=False, refs=1) + pps()
    stream += nal(5, pcm(pcm(header(frame_only=False))).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2+first_parity,
                                frame_only=False, field=first_parity,
                                marking=marking((6, 0), (2, 1)))).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2+(first_parity ^ 1),
                                frame_only=False, field=first_parity ^ 1)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*2,
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "mmco:2 0 1" in r.stderr
    assert "mmco:1 0 0" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("field", [None, 0, 1])
def test_b_picture_replaces_gray_gap_from_other_default_list(run_cli, tmp_path, field):
    fields = field is not None
    stream = sps(frame_only=not fields, refs=4) + pps()
    stream += nal(1, pcm(header(idr=False, frame=4, poc=8,
                                frame_only=not fields, field=field)).bytes())
    if fields:
        stream += nal(1, pcm(header(idr=False, frame=4, poc=9,
                                    frame_only=False, field=field ^ 1)).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=5, poc=6, ref=0,
                           frame_only=not fields, field=field).ue(1).bytes(), ref=0)
    if fields:
        stream += nal(1, header(kind=1, idr=False, frame=5, poc=7, ref=0,
                               frame_only=False, field=field ^ 1).ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32 if fields else 16)*2,
               ("-flags2", "+showall", "-skip_gray", "0", "-noref_gray", "1",
                "-loglevel", "debug", "-debug", "mmco"))
    assert "Frame num gap 4 0" in r.stderr
    assert "replacement of gray gap frame" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_frame_gray_replacement_rejects_an_unpaired_field_default(run_cli, tmp_path):
    params = (sps(frame_only=False, refs=4), pps())
    full = nal(1, pcm(pcm(header(idr=False, frame=4, poc=8,
                                frame_only=False))).bytes())
    # Remove both fields of the full reference. Keep the older gray frames
    # and a new, unpaired top field on opposite sides of the B-picture POC.
    top = nal(1, pcm(header(idr=False, frame=5, poc=12, frame_only=False,
                            field=0, marking=marking((1, 1), (1, 2)))).bytes())
    bidir = nal(1, header(kind=1, idr=False, frame=6, poc=10, ref=0,
                          frame_only=False).ue(2).bytes(), ref=0)
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[full], [top], [bidir], [good]],
                    params=params, height=32,
                    options=("-flags2", "+showall", "-skip_gray", "0", "-noref_gray", "1"))
    assert r.exit_code == 0, r.stderr
    assert "Missing reference picture, default is 65548" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


def test_invalid_idr_gap_then_reinit_in_one_packet(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad = nal(5, pcm(header(first=1, frame=4, poc=8)).bytes())
    wider = nal(5, pcm(pcm(header())).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path,
                    [[good], [bad, sps(width=2, refs=4), pps(), wider]],
                    params=(sps(refs=4), pps()))
    assert r.exit_code == 0, r.stderr
    assert "first_mb_in_slice overflow" in r.stderr
    assert "Reinit context to 32x16" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("fields", [False, True])
def test_reference_lists_at_maximum_dpb_capacity(run_cli, tmp_path, fields):
    stream = sps(frame_only=not fields, refs=16, poc_type=2) + pps()
    for frame in range(18):
        for parity in (0, 1) if fields else (None,):
            idr = frame == 0 and parity in (None, 0)
            stream += nal(5 if idr else 1,
                          pcm(header(idr=idr, frame=frame, poc_type=2,
                                     frame_only=not fields, field=parity)).bytes())
    # All 16 reference pictures (32 fields) are present for both B lists.
    for parity in (0, 1) if fields else (None,):
        stream += nal(1, header(kind=1, idr=False, frame=18, poc_type=2,
                               frame_only=not fields, field=parity, ref=0,
                               override=32 if fields else 16).ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32 if fields else 16)*19,
               ("-err_detect", "explode"))
    assert r.stderr == ""


@pytest.mark.parametrize("change", ["width", "height", "depth", "chroma", "crop"])
@pytest.mark.parametrize("threads", [1, 3])
def test_non_idr_sps_change_flushes_incompatible_references(run_cli, tmp_path, change, threads):
    changes = {"width": {"width": 2}, "height": {"height": 2},
               "depth": {"depth": 10}, "chroma": {"chroma": 2},
               "crop": {"crop": (0, 1, 0, 1)}}
    config = changes[change]
    depth, chroma = config.get("depth", 8), config.get("chroma", 1)
    stream = sps(refs=4) + pps() + nal(5, pcm(header()).bytes())
    stream += sps(refs=4, **config) + pps()
    # A predictive header forces list construction after the SPS update;
    # PCM macroblocks keep the decoded pixels independent of prediction.
    b = header(kind=0, idr=False, frame=1, poc=2)
    for _ in range(config.get("width", 1) * config.get("height", 1)):
        pcm(b, kind=0, depth=depth, chroma=chroma)
    stream += nal(1, b.bytes())
    stream += sps(refs=4) + pps() + nal(5, pcm(header()).bytes())
    src = tmp_path / "parameter-changes.264"
    src.write_bytes(stream)
    r = run_cli("-hide_banner", "-loglevel", "debug", "-threads", str(threads),
                "-thread_type", "frame", "-f", "h264", "-i", str(src),
                "-filter_threads", "1", "-threads", "1", "-f", "null", "-")
    assert r.exit_code == 0, r.stderr
    assert "Discarding mismatching reference" not in r.stderr
    assert "mismatching reference" not in r.stderr
    if change == "crop":
        assert "3 frames decoded; 0 decode errors" in r.stderr
        assert "Reinit context to 16x16" in r.stderr
    else:
        assert "2 frames decoded; 0 decode errors" in r.stderr
        reinit = {"width": "32x16, pix_fmt: yuv420p",
                  "height": "16x32, pix_fmt: yuv420p",
                  "depth": "16x16, pix_fmt: yuv420p10le",
                  "chroma": "16x16, pix_fmt: yuv422p"}
        assert "Reinit context to " + reinit[change] in r.stderr


def test_repeated_short_to_long_conversion_cannot_alias_both_lists(run_cli, tmp_path):
    stream = sps(refs=4) + pps() + nal(5, pcm(header()).bytes())
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2,
                                marking=marking((3, 0, 0), (3, 0, 0),
                                                (6, 1), (6, 1)))).bytes())
    stream += nal(1, pcm(header(idr=False, frame=2, poc=4,
                                marking=marking((4, 0)))).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-loglevel", "debug", "-debug", "mmco", "-err_detect", "explode"))
    assert "mmco:3 0 0" in r.stderr
    assert "mmco:6 0 1" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


def test_excess_long_references_discard_first_occupied_slot(run_cli, tmp_path):
    stream = sps(refs=1) + pps() + nal(5, pcm(header(long_idr=True)).bytes())
    for frame in range(1, 16):
        stream += nal(1, pcm(header(idr=False, frame=frame, poc=2*frame,
                                    marking=marking((6, frame)))).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*16,
               ("-loglevel", "debug", "-debug", "mmco"))
    assert "number of reference frames (2+0) exceeds max (1;" in r.stderr
    assert "mmco:6 0 15" in r.stderr
    assert "16 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("opcode", [7, 31, 64])
def test_invalid_mmco_opcode_is_rejected_before_execution(run_cli, tmp_path, opcode):
    good = nal(5, pcm(header()).bytes())
    bad = nal(1, header(idr=False, frame=1, poc=2,
                        marking=marking((opcode,))).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path, [[good], [bad], [good]],
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    # Out-of-range Golomb prefixes use the decoder's sentinel 32.
    decoded_opcode = opcode if opcode <= 31 else 32
    assert f"illegal memory management control operation {decoded_opcode}" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_sps_reference_limit_is_checked_before_picture_allocation(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    r = run_packets_h264_refs__ff_h264_build_ref_list_and9(run_cli, tmp_path,
                    [[good], [sps(refs=17), pps(), good], [good]])
    assert r.exit_code == 0, r.stderr
    assert "too many reference frames 17" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr

# ---- targeted: h264_ps__ff_h264_decode_seq_parameter_set_and1 ----
# H.264 parameter-set branches exercised by complete ffmpeg CLI decodes.
@pytest.mark.parametrize("timing", [False, True])
@pytest.mark.parametrize("weighted", [False, True])
def test_parameter_set_debug_clock_and_weighted_prediction(
    run_cli, tmp_path, timing, weighted,
):
    # An I_PCM picture makes the decoded samples independent of prediction,
    # while the PPS still carries the weighted_pred_flag printed by -debug.
    stream = sps(vui=vui(False, False, timing=timing, tick=3, scale=150))
    stream += pps(weighted=weighted) + nal(5, pcm(header()).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(),
        ("-loglevel", "debug", "-debug", "pict", "-err_detect", "explode"),
    )
    clock = "3/150" if timing else "0/0"
    assert f"crop:0/0/0/0 VUI 420 {clock} b8 reo:0" in result.stderr
    prediction = "weighted" if weighted else ""
    assert (
        f"pps:0 sps:0 CAVLC slice_groups:1 ref:1/1 {prediction} "
        "qp:26/26/0/0 LPAR"
    ) in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


@pytest.mark.parametrize("inference", [False, True])
def test_parameter_set_debug_without_vui_and_with_cabac(
    run_cli, tmp_path, inference,
):
    coder = Cabac()
    i_flat(coder, "i4")
    stream = direct_sps(width=1, height=1, refs=2, inference=inference)
    stream += pps(cabac=True, weighted=True)
    stream += nal(5, cabac_slice(header(), coder))
    result = decode(
        run_cli, tmp_path, stream, flat_frame(),
        ("-loglevel", "debug", "-debug", "pict", "-err_detect", "explode"),
    )
    direct = "8B8" if inference else ""
    assert f"1x1 FRM {direct} crop:0/0/0/0  420 0/0 b8 reo:-1" in result.stderr
    assert "pps:0 sps:0 CABAC slice_groups:1 ref:1/1 weighted" in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


def test_pps_sps_id_outside_table_then_valid_picture(run_cli, tmp_path):
    # Code 35 maps to the nine-bit Golomb lookup's invalid sentinel 32,
    # which is MAX_SPS_COUNT. Code 32 itself maps to 31 in this lookup.
    # Put a rejected PPS before a fresh valid pair and check CLI recovery.
    stream = sps() + pps(pid=1, sid=35)
    stream += sps() + pps() + nal(5, pcm(header()).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(),
        ("-loglevel", "debug", "-debug", "pict"),
    )
    assert "sps_id 32 out of range" in result.stderr
    assert "pps:0 sps:0 CAVLC slice_groups:1 ref:1/1" in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


def _unequal_depth_sps():
    # Stop after the two depths: the equality guard rejects the SPS here.
    bits = Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(1).ue(0).ue(7)
    return nal(7, bits.bytes())


def _large_frame_num_sps():
    bits = Bits().u(66, 8).u(0, 8).u(30, 8).ue(0).ue(13)
    return nal(7, bits.bytes())


@pytest.mark.parametrize("bad,diagnostic", [
    (sps(depth=15), "illegal bit depth value (15, 15)"),
    (_unequal_depth_sps(), "Different chroma and luma bit depth"),
    (_large_frame_num_sps(), "log2_max_frame_num_minus4 out of range (0-12): 13"),
    (sps(height=1 << 27), "height overflow"),
])
def test_sps_rejected_by_earlier_range_guards_then_recovers(
    run_cli, tmp_path, bad, diagnostic,
):
    stream = bad + sps() + pps() + nal(5, pcm(header()).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(), ("-loglevel", "warning"),
    )
    assert diagnostic in result.stderr

# ---- targeted: h264_mb_template__hl_decode_mb_444_complex_and1 ----
# Exercise complex H.264 reconstruction through the ffmpeg CLI.
@pytest.mark.parametrize("chroma", [1, 3])
@pytest.mark.parametrize("depth", [8, 10])
def test_mbaff_field_motion_reference_conversion(run_cli, tmp_path, chroma, depth):
    """Both fields use 16x16, split, and mixed-list inter prediction."""
    stream = sps(width=2, height=2, chroma=chroma, depth=depth,
                 frame_only=False, mbaff=True, refs=4) + pps()
    b = header(frame_only=False)
    for index in range(8):
        if index % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=4, frame_only=False)
    for index in range(8):
        motion(b, 0, index // 2, refs=2,
               field_flag=True if index % 2 == 0 else None)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0, frame_only=False)
    for index in range(8):
        # B_L0_L1_16x8 and B_L0_L1_8x16 leave unused references
        # in opposite parts of each list's cache.
        motion(b, 1, 8 + index % 2, refs=2,
               field_flag=True if index % 2 == 0 else None)
    stream += nal(1, b.bytes(), ref=0)
    result = decode(run_cli, tmp_path, stream,
                    flat_frame(32, 64, chroma, depth) * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""


def test_progressive_444_intra_border_exchange(run_cli, tmp_path):
    """Exercise the 8-bit template's fixed simple argument as well."""
    stream = sps(width=3, height=3, chroma=3) + pps()
    b = header(deblock=0)
    for _ in range(9):
        b.ue(0)
        b.s += "1" * 16
        b.ue(1)
    stream += nal(5, b.bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma=3),
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("chroma", [1, 3])
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("field", [False, True])
def test_mbaff_intra_borders(run_cli, tmp_path, chroma, depth, field):
    """DC prediction and filtering preserve a constant lossless picture."""
    stream = sps(width=3, height=3, chroma=chroma, depth=depth,
                 frame_only=False, mbaff=True, bypass=True, profile=244) + pps()
    b = header(frame_only=False, deblock=0, qp_delta=-26 - 6 * (depth - 8))
    for index in range(18):
        if index % 2 == 0:
            b.u(field)
        b.ue(0)
        b.s += "1" * 16  # DC intra 4x4 prediction throughout the MB.
        if chroma != 3:
            b.ue(0)
        b.ue(1 if chroma == 3 else 3)  # No residual.
    stream += nal(5, b.bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(48, 96, chroma, depth),
                    ("-err_detect", "explode"))
    assert result.stderr == ""

# ---- targeted: h264_picture__ff_h264_ref_picture_and2 ----
# Exercise H.264 picture references through ordinary ffmpeg decoding.
@pytest.mark.parametrize("threads", [1, 3])
@pytest.mark.parametrize("film_grain", [False, True])
def test_picture_references_reorder_and_reset(run_cli, tmp_path, threads, film_grain):
    # Frame threads copy both occupied and empty DPB slots. B pictures delay
    # output; the final IDR releases the references and starts a new picture.
    stream = sps() + pps()
    stream += grain(0) if film_grain else b""
    stream += nal(5, pcm(header(), value=41).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=2,
                            ref=0, spatial=False).ue(1).bytes(), ref=0)
    stream += nal(1, header(kind=0, idr=False, frame=2, poc=6).ue(1).bytes())
    stream += nal(5, pcm(header(), value=197).bytes())

    result = decode(
        run_cli, tmp_path, stream,
        flat_frame(value=41) * 4 + flat_frame(value=197),
        ("-threads", str(threads), "-thread_type", "frame",
         "-err_detect", "explode"),
    )
    assert result.stderr == ""


def test_hardware_acceleration_list(run_cli):
    # The supplied binary has no hardware decoder backends to select.
    result = run_cli("-hide_banner", "-hwaccels")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "Hardware acceleration methods:"

from test_r1_h264_weight_fields import weights


# ---- targeted: h264_mb__mc_dir_part_p1of7 ----
# CLI reconstruction tests for the inlined H.264 motion compensators.
@pytest.mark.parametrize("chroma,depth,zero_qp", [
    (1, 8, False), (1, 8, True), (1, 10, False),
    (2, 8, False), (2, 8, True), (2, 10, False),
    (3, 8, False), (3, 10, False),
])
@pytest.mark.parametrize("weighted", [False, True])
@pytest.mark.parametrize("mv", [(0, 0), (-1, -1)])
def test_motion_chroma_and_reference_edges(
    run_cli, tmp_path, chroma, depth, zero_qp, weighted, mv
):
    # A 3x3 grid supplies both interior and boundary macroblocks. A constant
    # reference gives an exact pixel oracle even for fractional, clipped MVs.
    stream = sps(width=3, height=3, chroma=chroma, depth=depth)
    stream += pps(bipred=int(weighted))
    b = header()
    for _ in range(9):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())

    # Establish the future reference used by B pictures, without weighting it.
    b = header(kind=0, idr=False, frame=1, poc=8)
    for _ in range(9):
        motion(b, 0, 0)
    stream += nal(1, b.bytes())

    # L0-only, L1-only and bidirectional partitions exercise the two standard
    # call sites and all three weighted call sites of mc_dir_part().
    shapes = [(1, 0), (2, 0), (3, 0), (20, 0), (21, 0),
              (22, 8), (22, 12)]
    for index, (mbtype, sub) in enumerate(shapes):
        b = header(kind=1, idr=False, frame=2, poc=1 + index,
                   ref=0, spatial=False,
                   qp_delta=-26 if zero_qp else 0,
                   weights=weights(chroma, 2) if weighted else None)
        for _ in range(9):
            motion(b, 1, mbtype, sub, mv)
        stream += nal(1, b.bytes(), ref=0)

    result = decode(run_cli, tmp_path, stream,
                    flat_frame(48, 48, chroma, depth) * (2 + len(shapes)),
                    ("-err_detect", "explode"))
    assert result.stderr == ""

# ---- targeted: h264_mb__xchg_mb_border_p4of4 ----
# Decode small intra pictures through ffmpeg's public command line.
@pytest.mark.parametrize("chroma", [1, 2, 3])
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("layout", ["progressive", "mbaff_frame", "mbaff_field"])
@pytest.mark.parametrize("lossless", [False, True])
def test_intra_border_exchange(run_cli, tmp_path, chroma, depth, layout, lossless):
    """Both picture edges and interior MBs must decode to exact DC pixels."""
    mbaff = layout != "progressive"
    stream = sps(width=3, height=3, chroma=chroma, depth=depth,
                 frame_only=not mbaff, mbaff=mbaff, bypass=lossless,
                 profile=244) + pps()
    b = header(frame_only=not mbaff, deblock=0,
               qp_delta=-26 - 6 * (depth - 8) if lossless else 0)
    for index in range(18 if mbaff else 9):
        if mbaff and index % 2 == 0:
            b.u(layout == "mbaff_field")
        b.ue(0)  # Intra 4x4, DC prediction, no residual.
        b.s += "1" * 16
        if chroma != 3:
            b.ue(0)
        b.ue(1 if chroma == 3 else 3)
    stream += nal(5, b.bytes())
    result = decode(run_cli, tmp_path, stream,
                    flat_frame(48, 96 if mbaff else 48, chroma, depth),
                    ("-err_detect", "explode"))
    assert result.stderr == ""

# ---- targeted: h264_mb__xchg_mb_border_p2of4 ----
# CLI regression coverage for the H.264 intra macroblock border exchanges.
@pytest.mark.parametrize("chroma", [1, 2, 3])
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("layout", ["progressive", "mbaff_frame", "mbaff_field"])
@pytest.mark.parametrize("lossless", [False, True])
def test_intra_border_exchange_h264_mb__xchg_mb_border_p2of4(run_cli, tmp_path, chroma, depth, layout, lossless):
    """Left, interior and right intra MBs exchange borders in every template.

    The PCM row supplies known upper pixels. The following DC intra rows
    exercise both directions of border exchange and both top-left cases.
    MBAFF and lossless QP select the complex reconstruction templates.
    """
    mbaff = layout != "progressive"
    stream = sps(width=3, height=3, chroma=chroma, depth=depth,
                 frame_only=not mbaff, mbaff=mbaff, bypass=lossless,
                 profile=244 if lossless else 100) + pps()
    b = header(frame_only=not mbaff, deblock=0,
               qp_delta=-26-6*(depth-8) if lossless else 0)
    for index in range(18 if mbaff else 9):
        if mbaff and index % 2 == 0:
            b.u(layout == "mbaff_field")
        if index < (6 if mbaff else 3):
            pcm(b, chroma=chroma, depth=depth)
        else:
            b.ue(0)  # I_NxN, sixteen predicted DC modes, no residual.
            b.s += "1" * 16
            if chroma != 3:
                b.ue(0)
            b.ue(1 if chroma == 3 else 3)
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream,
               flat_frame(48, 96 if mbaff else 48, chroma, depth),
               ("-err_detect", "explode"))
    assert r.stderr == ""

# ---- targeted: h264_mb__mc_dir_part_p4of7 ----
# CLI checks for the chroma-specialized mc_dir_part call sites.
# 
# Each B picture includes square and rectangular L0, L1, and bidirectional
# partitions. Plain prediction covers both mc_part_std calls; explicit weights
# cover the two bidirectional calls and the single-list weighted call.
@pytest.mark.parametrize(
    "chroma,depth,layout",
    [
        (3, 10, "progressive"),  # 444_complex (high depth)
        (2, 8, "zero_qp"),      # 422_complex
        (1, 8, "zero_qp"),      # 420_complex
        (2, 10, "progressive"), # 422_simple_16
        (1, 10, "progressive"), # 420_simple_16
        (3, 8, "progressive"),  # 444_simple_8
        (2, 8, "progressive"),  # 422_simple_8
        (1, 8, "progressive"),  # 420_simple_8
        (2, 8, "field"),        # 422_complex, MBAFF field MBs
        (1, 8, "field"),        # 420_complex, chroma field adjustment
    ],
)
@pytest.mark.parametrize("weighted", [False, True], ids=["plain", "weighted"])
def test_chroma_motion_specializations(run_cli, tmp_path, chroma, depth, layout, weighted):
    field = layout == "field"
    count = 12 if field else 6
    stream = sps(width=3, height=2, chroma=chroma, depth=depth,
                 frame_only=not field, mbaff=field, refs=4)
    stream += pps(bipred=1 if weighted else 0)

    # A constant PCM reference makes the complete decoded image predictable,
    # including chroma interpolation, rectangular second halves, and weights.
    b = header(frame_only=not field)
    for index in range(count):
        if field and index % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())
    b = header(kind=0, idr=False, frame=1, poc=8, frame_only=not field)
    for index in range(count):
        motion(b, 0, 0, field_flag=0 if field and index % 2 == 0 else None)
    stream += nal(1, b.bytes())

    b = header(kind=1, idr=False, frame=2, poc=2, ref=0,
               frame_only=not field, deblock=1,
               qp_delta=-26 if layout == "zero_qp" else 0,
               weights=weights(chroma, 2) if weighted else None)
    shapes = (1, 2, 3, 4, 6, 20)
    for index in range(count):
        mb_type = shapes[index // 2 if field else index]
        motion(b, 1, mb_type, mv=(1, -3), refs=2 if field else 1,
               field_flag=1 if field and index % 2 == 0 else None)
    stream += nal(1, b.bytes(), ref=0)

    result = decode(run_cli, tmp_path, stream,
                    flat_frame(48, 64 if field else 32, chroma, depth) * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""

from test_r1_h264_residual import SCAN4
from test_r2_h264_dense_residual import ZIG8


# ---- targeted: h264_cabac__decode_cabac_residual_internal_p1of2 ----
# User-facing H.264 CABAC decodes, checked against every output sample.
def coefficients(pattern, count):
    if pattern == "early":
        return {0: 1, 3: -1}
    if pattern == "last":
        return {count - 1: -1}
    return {i: 1 if i % 2 else -1 for i in range(count)}


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 3])
@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("pattern", ["early", "last", "dense"])
def test_cabac_nondc_significance(run_cli, tmp_path, depth, chroma, large, pattern):
    """Only the bottom-right block is coded, so prediction stays constant."""
    c = Cabac(qp=0).bin(3, 0)
    if large:
        c.bin(399, 1)
    for _ in range(4 if large else 16):
        c.bin(68, 1)
    if chroma != 3:
        c.bin(64, 0)
    for ctx, value in ((73, 0), (74, 0), (75, 0), (76, 1)):
        c.bin(ctx, value)
    if chroma != 3:
        c.bin(77, 0)
    c.bin(60, 0)
    values = coefficients(pattern, 64 if large else 16)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    for plane in range(3 if chroma == 3 else 1):
        if large:
            cat = (5, 9, 13)[plane]
            if chroma == 3:
                c.bin((1012, 1016, 1020)[plane], 1)
            residual_cabac(EarlyLast8(c, cat).start(), values,
                           cat=cat, cbf=False, maxcoeff=64)
        else:
            for block in range(4):
                residual_cabac(c, values if block == 3 else {},
                               cat=(2, 8, 12)[plane], ctx=(93, 468, 480)[plane])
        for pos, value in values.items():
            raster = (ZIG8 if large else SCAN4)[pos]
            side, origin = (8, 8) if large else (4, 12)
            index = plane*256 + (origin+raster//side)*16 + origin+raster % side
            put_sample(expected, index, (1 << (depth-1))+value, depth)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=True, transform=large)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    result = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 3])
@pytest.mark.parametrize("pattern", ["early", "last", "dense"])
def test_cabac_luma_dc_significance(run_cli, tmp_path, depth, chroma, pattern):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
    if chroma != 3:
        c.bin(64, 0)
    c.bin(60, 0)
    values = coefficients(pattern, 16)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    for plane in range(3 if chroma == 3 else 1):
        residual_cabac(c, values, cat=(0, 6, 10)[plane], ctx=(88, 463, 475)[plane])
        for pos, value in values.items():
            raster = SCAN4[pos]
            put_sample(expected, plane*256 + raster//4*64 + raster % 4*4,
                       (1 << (depth-1))+value, depth)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    result = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 2])
@pytest.mark.parametrize("pattern", ["early", "last", "dense"])
def test_cabac_chroma_dc_significance(run_cli, tmp_path, depth, chroma, pattern):
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 0).bin(9, 1).bin(10, 0)
    c.bin(64, 0).bin(60, 0).bin(88, 0)
    values = coefficients(pattern, 4*chroma)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    for plane in range(2):
        residual_cabac(DC422(c) if chroma == 2 else c, values,
                       cat=3, ctx=100, maxcoeff=4*chroma)
        for pos, value in values.items():
            block = ((0, 1, 2, 3) if chroma == 1 else (0, 2, 1, 4, 6, 3, 5, 7))[pos]
            index = 256 + plane*64*chroma + block//2*32 + block % 2*4
            put_sample(expected, index, (1 << (depth-1))+value, depth)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)+pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    result = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert result.stderr == ""

from test_r4_h264_chroma_blocks import test_chroma_residual_neighbor_contexts as _chroma_neighbors


# ---- targeted: h264_cabac__get_cabac_cbf_ctx ----
# Exercise CABAC coded-block contexts through complete ffmpeg CLI decodes.
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 2, 3])
@pytest.mark.parametrize("coded", [False, True])
def test_intra16_luma_dc_contexts(run_cli, tmp_path, depth, chroma, coded):
    """Intra16 DC uses the luma context family for each full-size plane."""
    c = Cabac(qp=0)
    c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
    if chroma != 3:
        c.bin(64, 0)
    c.bin(60, 0)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    for plane in range(3 if chroma == 3 else 1):
        residual_cabac(c, {0: 1} if coded else {}, cat=(0, 6, 10)[plane],
                       ctx=(88, 463, 475)[plane])
        if coded:
            put_sample(expected, plane * 256, (1 << (depth - 1)) + 1, depth)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps(cabac=True)
    stream += nal(5, cabac_slice(header(qp_delta=-26-6*(depth-8)), c))
    result = decode(run_cli, tmp_path, stream, bytes(expected),
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 2])
@pytest.mark.parametrize("pattern", ["dc_last", "alternating"])
def test_subsampled_chroma_dc_contexts(run_cli, tmp_path, depth, chroma, pattern):
    """420 and 422 use distinct DC call sites, with changing neighbor flags.

    The shared builder invokes run_cli and checks both decoded frames byte for
    byte, including the signed DC and AC residuals in each chroma plane.
    """
    _chroma_neighbors(run_cli, tmp_path, "cabac", chroma, depth, pattern)

# ---- targeted: h264_mb__mc_part_std_and2 ----
# Decode valid IPB streams through the chroma motion specializations.
@pytest.mark.parametrize("chroma", [1, 2, 3], ids=["420", "422", "444"])
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("zero_qp", [False, True], ids=["normal", "complex"])
@pytest.mark.parametrize("weighted", [False, True], ids=["standard", "weighted"])
def test_chroma_motion_cli(run_cli, tmp_path, chroma, depth, zero_qp, weighted):
    # At QP zero reconstruction selects the complex template. Nonzero QP
    # selects simple_8/simple_16 (high-depth 4:4:4 always uses complex).
    stream = sps(width=2, height=2, chroma=chroma, depth=depth)
    stream += pps(weighted=weighted, bipred=int(weighted))
    b = header()
    for _ in range(4):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())

    qp_delta = -26 - 6 * (depth - 8) if zero_qp else 0
    for kind, frame, poc, reference in [(0, 1, 4, 3), (1, 2, 2, 0)]:
        b = header(kind=kind, idr=False, frame=frame, poc=poc,
                   ref=reference, qp_delta=qp_delta,
                   weights=weights(chroma, kind + 1) if weighted else None)
        # Exercise offsets in split blocks as well as L0, L1, and bidirectional
        # prediction. A flat reference remains exact even for fractional MVs;
        # the explicit weights (sample/2 + midpoint/2) also preserve it.
        for mbtype in ([0, 1, 2, 3] if kind == 0 else [1, 2, 3, 22]):
            motion(b, kind, mbtype, sub=3, mv=(1, -3))
        stream += nal(1, b.bytes(), ref=reference)

    result = decode(run_cli, tmp_path, stream,
                    flat_frame(32, 32, chroma, depth) * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""

# ---- targeted: h264_mb__mc_dir_part_p2of5 ----
# Decode motion partitions through the eight compiled chroma specializations.
# 
# The requested 273/283 edges belong to subsampled chroma implementations;
# their enclosing constant `chroma_idc == 3` guard excludes those edges.
# These cases exercise the callers and the corresponding reachable 444 edges.
SPECIALIZATIONS = [
    pytest.param(3, 8, True, id="444-complex"),
    pytest.param(2, 8, True, id="422-complex"),
    pytest.param(1, 8, True, id="420-complex"),
    pytest.param(2, 10, False, id="422-simple-16"),
    pytest.param(1, 10, False, id="420-simple-16"),
    pytest.param(3, 8, False, id="444-simple-8"),
    pytest.param(2, 8, False, id="422-simple-8"),
    pytest.param(1, 8, False, id="420-simple-8"),
]


@pytest.mark.parametrize("chroma,depth,zero_qp", SPECIALIZATIONS)
@pytest.mark.parametrize("weighted", [False, True], ids=["plain", "weighted"])
def test_motion_chroma_guards_and_partitions(
    run_cli, tmp_path, chroma, depth, zero_qp, weighted
):
    # PCM makes every reference plane constant. Interpolation, edge extension,
    # averaging, and the chosen explicit weights must all preserve its value.
    stream = sps(width=3, height=3, chroma=chroma, depth=depth)
    stream += pps(weighted=weighted, bipred=int(weighted))
    b = header()
    for _ in range(9):
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())

    qp_delta = -26 - 6 * (depth - 8) if zero_qp else 0
    p_weights = weights(chroma, 1) if weighted else None
    b_weights = weights(chroma, 2) if weighted else None
    b = header(kind=0, idr=False, frame=1, poc=8, qp_delta=qp_delta,
               weights=p_weights)
    # Square and rectangular macroblocks plus every P subpartition shape.
    p_shapes = [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (3, 2),
                (3, 3), (4, 0), (0, 0)]
    for mb_type, sub in p_shapes:
        inter_mb(b, 0, mb_type, sub)
    stream += nal(1, b.bytes())

    # Each direction (L0, L1, and both) sees a square, 16x8, and 8x16.
    # Zero motion permits direct access; fractional outward motion also
    # exercises edge emulation. Both B pictures reference the same I/P pair.
    b_shapes = [1, 4, 5, 2, 6, 7, 3, 20, 21]
    for poc, mv in [(2, (0, 0)), (4, (1, -3))]:
        b = header(kind=1, idr=False, frame=2, poc=poc, ref=0,
                   spatial=False, qp_delta=qp_delta, weights=b_weights)
        for mb_type in b_shapes:
            inter_mb(b, 1, mb_type, mv=mv)
        stream += nal(1, b.bytes(), ref=0)

    result = decode(
        run_cli, tmp_path, stream, flat_frame(48, 48, chroma, depth) * 4,
        ("-err_detect", "explode"),
    )
    assert result.stderr == ""

# ---- targeted: h264_mb__mc_dir_part_p4of5 ----
# Decode H.264 motion at the guards of the field chroma edge check.
SPECIALIZATIONS_h264_mb__mc_dir_part_p4of5 = [
    pytest.param(3, 8, True, False, id="444-complex"),
    pytest.param(2, 8, True, False, id="422-complex"),
    pytest.param(1, 8, True, False, id="420-complex"),
    pytest.param(2, 10, False, False, id="422-simple-16"),
    pytest.param(1, 10, False, False, id="420-simple-16"),
    pytest.param(3, 8, False, False, id="444-simple-8"),
    pytest.param(2, 8, False, False, id="422-simple-8"),
    pytest.param(1, 8, False, False, id="420-simple-8"),
    pytest.param(3, 8, False, True, id="444-mbaff"),
    pytest.param(2, 8, False, True, id="422-mbaff"),
    pytest.param(1, 8, False, True, id="420-mbaff-8"),
    pytest.param(1, 10, False, True, id="420-mbaff-10"),
]


@pytest.mark.parametrize("chroma,depth,zero_qp,mbaff", SPECIALIZATIONS_h264_mb__mc_dir_part_p4of5)
@pytest.mark.parametrize("weighted", [False, True], ids=["plain", "weighted"])
@pytest.mark.parametrize("mv", [(0, 0), (1, -128)], ids=["interior-and-bottom", "above-top"])
def test_field_chroma_motion_guards(run_cli, tmp_path, chroma, depth, zero_qp, mbaff, weighted, mv):
    # A constant PCM reference makes the expected output independent of motion,
    # interpolation and edge extension. Explicit weights preserve the midpoint
    # at both depths: sample/2 + (64 << (depth - 8)).
    count = 18 if mbaff else 9
    stream = sps(width=3, height=3, chroma=chroma, depth=depth,
                 frame_only=not mbaff, mbaff=mbaff, refs=4)
    stream += pps(weighted=weighted, bipred=int(weighted))
    b = header(frame_only=not mbaff)
    for index in range(count):
        if mbaff and index % 2 == 0:
            b.u(0)
        pcm(b, chroma=chroma, depth=depth)
    stream += nal(5, b.bytes())

    qp_delta = -26 - 6 * (depth - 8) if zero_qp else 0
    for kind, frame, poc, reference in [(0, 1, 8, 3), (1, 2, 2, 0)]:
        b = header(kind=kind, idr=False, frame=frame, poc=poc,
                   ref=reference, spatial=False, frame_only=not mbaff,
                   qp_delta=qp_delta,
                   weights=weights(chroma, kind + 1) if weighted else None)
        for index in range(count):
            # Every field row contains L0, L1 and bidirectional B prediction,
            # so all five inlined mc_dir_part calls see top/interior/bottom.
            column = (index // 2 if mbaff else index) % 3
            mbtype = column + 1 if kind else 0
            motion(b, kind, mbtype, mv=mv, refs=2 if mbaff else 1,
                   field_flag=True if mbaff and index % 2 == 0 else None)
        stream += nal(1, b.bytes(), ref=reference)

    result = decode(run_cli, tmp_path, stream,
                    flat_frame(48, 96 if mbaff else 48, chroma, depth) * 3,
                    ("-err_detect", "explode"))
    assert result.stderr == ""

import struct


# ---- targeted: h264_mb__dctcoef_get_and2 ----
# CLI reconstruction and reference-wait regressions for h264_mb.c.
@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("chroma", [1, 2])
def test_lossless_chroma_coefficient_reads(run_cli, tmp_path, depth, chroma):
    b = header(qp_delta=-26-6*(depth-8)).ue(7).ue(0).se(0)
    cavlc(b, {})
    for _ in range(2):
        cavlc(b, {0: 1}, maxcoeff=4*chroma)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244)
    stream += pps() + nal(5, b.bytes())
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    value = (1 << (depth-1))+1
    sample = bytes([value]) if size == 1 else struct.pack("<H", value)
    for index in (256, 256+64*chroma):
        expected[index*size:(index+1)*size] = sample
    result = decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))
    assert result.stderr == ""


def test_mbaff_last_field_reference(run_cli, tmp_path):
    # Sixteen decoded references provide all 32 field reference indices.
    # The top MB's field index 31 becomes ref_cache index 47, so the wait
    # loop advances to ref=48 before its first condition exits.
    stream = sps(frame_only=False, mbaff=True, refs=16, poc_type=2) + pps(refs=16)
    for frame in range(16):
        b = header(idr=frame == 0, frame=frame, poc_type=2, frame_only=False)
        b.u(0)
        pcm(pcm(b))
        stream += nal(5 if frame == 0 else 1, b.bytes())
    b = header(kind=0, idr=False, frame=0, poc_type=2, frame_only=False, ref=0)
    for mb in range(2):
        b.ue(0)
        if mb == 0:
            b.u(1)  # Field-coded macroblock pair.
        b.ue(0).ue(31).se(0).se(0).ue(0)
    stream += nal(1, b.bytes(), ref=0)
    result = decode(run_cli, tmp_path, stream, flat_frame(16, 32)*17,
                    ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("first_parity", [0, 1])
@pytest.mark.parametrize("kind", [0, 1])
def test_complementary_fields_share_reference_progress(run_cli, tmp_path, first_parity, kind):
    first = nal(5, pcm(header(frame_only=False, field=first_parity,
                               poc=first_parity)).bytes())
    second = nal(1, header(kind=kind, idr=False, frame_only=False,
                           field=first_parity ^ 1, poc=first_parity ^ 1).ue(1).bytes())
    src, dst = tmp_path / "fields.mkv", tmp_path / "fields.yuv"
    src.write_bytes(matroska([[first, second]],
                             params=(sps(frame_only=False), pps()), height=32))
    result = run_cli("-hide_banner", "-loglevel", "error", "-threads", "3",
                     "-thread_type", "frame", "-err_detect", "explode", "-i", str(src),
                     "-fps_mode", "passthrough", "-c:v", "rawvideo", "-threads", "1",
                     "-f", "rawvideo", "-y", str(dst))
    assert result.exit_code == 0, result.stderr
    assert dst.read_bytes() == flat_frame(16, 32), result.stderr
    assert result.stderr == ""


@pytest.mark.parametrize("kind", [0, 1])
def test_frame_threaded_concealment_recovers_to_idr(run_cli, tmp_path, kind):
    b = header()
    for _ in range(4):
        pcm(b)
    good = nal(5, b.bytes())
    b = pcm(header(kind=kind, idr=False, frame=1, poc=2), kind=kind)
    b.ue(0).ue(60)  # Invalid P/B macroblock after one decoded PCM block.
    bad = nal(1, b.bytes())
    src = tmp_path / "conceal.mkv"
    src.write_bytes(matroska([[good], [bad], [good]],
                             params=(sps(width=2, height=2), pps()), width=32, height=32))
    result = run_cli("-hide_banner", "-loglevel", "debug", "-threads", "3",
                     "-thread_type", "frame", "-enable_er", "1", "-flags", "+output_corrupt",
                     "-i", str(src), "-f", "null", "-")
    assert result.exit_code == 0, result.stderr
    assert "concealing" in result.stderr
    assert "3 frames decoded; 0 decode errors" in result.stderr

# ---- targeted: h264_slice__h264_slice_init_and10 ----
# Targeted slice-state tests through the public ffmpeg command line.
def packets_cli(run_cli, tmp_path, packets, *, params=None, width=16, height=16,
                options=()):
    src = tmp_path / "slices.mkv"
    src.write_bytes(matroska(packets, params=params, width=width, height=height))
    return run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                   *options, "-i", str(src), "-filter_threads", "1",
                   "-threads", "1", "-f", "null", "-")


@pytest.mark.parametrize("restriction", [False, True])
def test_fixed_intra_and_reordered_b_diagnostics(run_cli, tmp_path, restriction):
    stream = sps(vui=vui(False, False, reorder=0) if restriction else None)
    stream += pps(bipred=2)
    stream += nal(5, pcm(header(fixed=True)).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=4).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=2, ref=0).ue(1).bytes(), ref=0)
    stream += nal(5, pcm(header(fixed=True)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*4,
               ("-skip_loop_filter", "nointra", "-debug", "pict", "-loglevel", "debug"))
    assert "I fix IDR" in r.stderr
    assert "weight:0 " in r.stderr
    assert "4 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("preferred", [2, 255])
def test_unusable_alternative_transfer_is_ignored(run_cli, tmp_path, preferred):
    # video_signal_type_present, but no colour_description follows it.
    v = Bits().u(0).u(0).u(1).u(5, 3).u(0).u(0)
    v.u(0).u(0).u(0).u(0).u(0).u(0)
    stream = sps(vui=v.s)+pps()+sei(147, bytes([preferred]))
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), ("-err_detect", "explode"))
    assert r.stderr == ""


def test_x264_userdata_build_and_luma_only_weight(run_cli, tmp_path):
    stream = sps()+pps()+sei(5, bytes(range(16))+b"x264 - core 160\x00")
    stream += nal(5, pcm(header()).bytes())
    stream += pps(weighted=True)
    weights = Bits().ue(0).ue(0).u(1).se(2).se(-128).u(0).s
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=2,
                           weights=weights).ue(1).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2,
               ("-debug", "pict", "-loglevel", "debug", "-err_detect", "explode"))
    assert "2 frames decoded; 0 decode errors" in r.stderr
    assert "weight:1 " in r.stderr


@pytest.mark.parametrize("long_idr,poc", [(False, 6), (True, 1)])
def test_implicit_weights_outside_scaling_range_and_long_refs(run_cli, tmp_path, long_idr, poc):
    stream = sps(refs=4)+pps(bipred=2)
    stream += nal(5, pcm(header(long_idr=long_idr)).bytes())
    stream += nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes())
    stream += nal(1, header(kind=1, idr=False, frame=2, poc=poc,
                           ref=0).ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-debug", "pict", "-loglevel", "debug", "-err_detect", "explode"))
    assert "3 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("recovery", [0, 1])
def test_recovery_target_is_a_nonreference_predictive_picture(run_cli, tmp_path, recovery):
    good = nal(5, pcm(header()).bytes())
    point = sei(6, Bits().ue(recovery).u(1).u(0).u(0, 2).bytes())
    picture = nal(1, pcm(header(kind=0, idr=False, frame=1, poc=2,
                                ref=0), kind=0).bytes(), ref=0)
    r = packets_cli(run_cli, tmp_path, [[good], [point, picture], [good]],
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


def test_metadata_only_startup_synthesizes_gap_references(run_cli, tmp_path):
    picture = nal(1, header(kind=0, idr=False, frame=4, poc=8).ue(1).bytes())
    good = nal(5, pcm(header()).bytes())
    r = packets_cli(run_cli, tmp_path, [[picture], [good]],
                    params=(sps(refs=4), pps()), options=("-skip_pred", "all",
                    "-skip_idct", "all", "-err_detect", "0", "-flags2", "+showall"))
    assert r.exit_code == 0, r.stderr
    assert "Frame num gap 4 0" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_invalid_picture_timing_explode_then_idr_recovery(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad_timing = sei(1, Bits().u(0, 10).u(9, 4).bytes())
    r = packets_cli(run_cli, tmp_path, [[bad_timing, good], [good]],
                    params=(sps(vui=vui()), pps()), options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "Error processing a picture timing SEI" in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr


def test_field_picture_timing_with_mbaff_capable_sps(run_cli, tmp_path):
    stream = sps(frame_only=False, mbaff=True, vui=vui(False, False))+pps()
    timing = sei(1, Bits().u(3, 4).u(0).u(0).bytes())
    for parity in (0, 1):
        stream += timing+nal(5 if parity == 0 else 1,
            pcm(header(idr=parity == 0, frame_only=False, field=parity,
                       poc=parity)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32),
               ("-err_detect", "explode", "-loglevel", "debug"))
    assert "1 frames decoded; 0 decode errors" in r.stderr


@pytest.mark.parametrize("error_mode", ["0", "explode"])
def test_pending_damaged_first_field_on_slice_threads(run_cli, tmp_path, error_mode):
    good = nal(5, pcm(pcm(header(frame_only=False))).bytes())
    # Complete header, invalid I macroblock type in the queued first field.
    bad = nal(1, header(idr=False, frame=1, poc=2, frame_only=False,
                        field=0).ue(99).bytes())
    bottom = nal(1, pcm(header(idr=False, frame=1, poc=3,
                               frame_only=False, field=1)).bytes())
    r = packets_cli(run_cli, tmp_path, [[good], [bad, bottom], [good]],
                    params=(sps(frame_only=False), pps()), height=32,
                    options=("-threads", "3", "-thread_type", "slice",
                             "-err_detect", error_mode))
    assert r.exit_code == 0, r.stderr
    assert "error while decoding MB 0 0" in r.stderr
    expected = "2 frames decoded; 1 decode errors" if error_mode == "explode" else "3 frames decoded; 0 decode errors"
    assert expected in r.stderr


def test_pending_valid_fields_and_deferred_loop_filter(run_cli, tmp_path):
    params = (sps(width=3, height=2, frame_only=False), pps())
    b = header(frame_only=False, deblock=0)
    for _ in range(12):
        pcm(b)
    good = nal(5, b.bytes())
    pair = []
    for parity in (0, 1):
        for first in (0, 3):
            b = header(idr=False, frame=1, poc=2+parity, frame_only=False,
                       field=parity, first=first, deblock=0)
            for _ in range(3):
                pcm(b)
            pair.append(nal(1, b.bytes()))
    r = packets_cli(run_cli, tmp_path, [[good], pair], params=params, width=48,
                    height=64, options=("-threads", "3", "-thread_type", "slice",
                                       "-enable_er", "0", "-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_nonidr_at_idr_packet_boundary(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    other = nal(1, pcm(header(idr=False, frame=1, poc=2)).bytes())
    r = packets_cli(run_cli, tmp_path, [[good, other], [good]],
                    options=("-threads", "3", "-thread_type", "slice", "-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "decode_slice_header error" in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr


def test_cabac_slice_ends_in_middle_of_row(run_cli, tmp_path):
    stream = sps(width=2)+pps(cabac=True)
    for first in (0, 1):
        c = Cabac()
        i_flat(c, "i4")
        stream += nal(5, cabac_slice(header(first=first), c))
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 16),
               ("-err_detect", "explode"))
    assert r.stderr == ""


def test_cabac_invalid_macroblock_and_idr_recovery(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    # CABAC PCM type followed by too little data for the PCM samples.
    c = Cabac().bin(3, 1).terminate(1)
    bad = nal(1, cabac_slice(header(idr=False, frame=1, poc=2), c))
    r = packets_cli(run_cli, tmp_path, [[good], [pps(cabac=True), bad], [pps(), good]],
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "error while decoding MB 0 0" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("partial", [False, True])
def test_cavlc_trailing_bits_are_validated(run_cli, tmp_path, partial):
    good = nal(5, pcm(pcm(header())).bytes())
    b = pcm(header(idr=False, frame=1, poc=2))
    if not partial:
        pcm(b)
    b.u(0, 16)
    r = packets_cli(run_cli, tmp_path, [[good], [nal(1, b.bytes())], [good]],
                    params=(sps(width=2), pps()), width=32,
                    options=("-err_detect", "aggressive+explode"))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr
    if partial:
        assert "error while decoding MB 1 0" in r.stderr


def b_header(*, frame=2, poc=1, l0=1, l1=1, reorders=(None, None)):
    b = Bits().ue(0).ue(1).ue(0).u(frame, 4).u(poc, 4).u(1)
    b.u(1).ue(l0-1).ue(l1-1)
    for reorder in reorders:
        b.u(reorder is not None)
        if reorder is not None:
            b.s += reorder
    return b.se(0).ue(1)


@pytest.mark.parametrize("case", ["l1_long", "asymmetric", "large_scale", "sparse_long"])
def test_explicit_reference_lists_for_implicit_weights(run_cli, tmp_path, case):
    stream = sps(refs=4)+pps(bipred=2)
    stream += nal(5, pcm(header(long_idr=case in ("l1_long", "sparse_long"))).bytes())
    marking = Bits().ue(6).ue(2).ue(0).s if case == "sparse_long" else None
    stream += nal(1, pcm(header(idr=False, frame=1, poc=2, marking=marking)).bytes())
    short0 = Bits().ue(0).ue(1).ue(3).s
    short1 = Bits().ue(0).ue(0).ue(3).s
    long0 = Bits().ue(2).ue(0).ue(3).s
    if case == "l1_long":
        b = b_header(poc=3, reorders=(short1, long0))
    elif case == "asymmetric":
        b = b_header(l1=2)
    elif case == "sparse_long":
        b = b_header(poc=3, reorders=(Bits().ue(2).ue(2).ue(3).s, long0))
    else:
        b = b_header(poc=6, reorders=(short0, short1))
    stream += nal(1, b.ue(1).bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame()*3,
               ("-loglevel", "debug", "-debug", "pict", "-err_detect", "explode"))
    assert "3 frames decoded; 0 decode errors" in r.stderr
    assert "weight:2 " in r.stderr


def test_restriction_prevents_increasing_reorder_buffer(run_cli, tmp_path):
    units = []
    for frame, poc in enumerate((0, 8, 6, 4, 2)):
        units.append([nal(5 if frame == 0 else 1,
                         pcm(header(idr=frame == 0, frame=frame, poc=poc)).bytes())])
    r = packets_cli(run_cli, tmp_path, units,
                    params=(sps(vui=vui(False, False, reorder=0), refs=6), pps()),
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "Increasing reorder buffer" not in r.stderr
    # A zero-delay restriction discards the three late pictures.
    assert "no picture ooo" in r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_mmco_reset_after_a_delayed_nonkey_picture(run_cli, tmp_path):
    packets = []
    reset = Bits().ue(5).ue(0).s
    for frame, poc in enumerate((0, 2, 4, 6)):
        b = header(idr=frame == 0, frame=frame, poc=poc,
                   marking=reset if frame == 2 else None)
        packets.append([nal(5 if frame == 0 else 1, pcm(b).bytes())])
    r = packets_cli(run_cli, tmp_path, packets,
                    params=(sps(refs=4, vui=vui(False, False, reorder=1)), pps()),
                    options=("-err_detect", "explode", "-debug", "mmco"))
    assert r.exit_code == 0, r.stderr
    assert "4 frames decoded; 0 decode errors" in r.stderr


def test_nonidr_first_slice_replaces_picture_in_same_packet(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    # Equal frame_num passes the header consistency check, then a new
    # first_mb=0 reaches the packet-boundary guard with a non-IDR NAL.
    other = nal(1, pcm(header(idr=False, frame=0, poc=0)).bytes())
    r = packets_cli(run_cli, tmp_path, [[good, other], [good]],
                    options=("-threads", "3", "-thread_type", "slice", "-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "decode_slice_header error" in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr


@pytest.mark.parametrize("width", [1, 2])
def test_cavlc_skip_code_missing_rbsp_stop_bit(run_cli, tmp_path, width):
    good_bits = header()
    for _ in range(width):
        pcm(good_bits)
    good = nal(5, good_bits.bytes())
    # Keep the codeword in the byte buffer but omit rbsp_stop_one_bit.
    # RBSP sizing removes its last one; the bit reader overreads by one bit.
    bad = nal(1, header(kind=0, idr=False, frame=1, poc=2).ue(1).bytes(stop=False))
    r = packets_cli(run_cli, tmp_path, [[good], [bad], [good]],
                    params=(sps(width=width), pps()), width=width*16,
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr


def test_mbaff_independent_slices_defer_filtering_and_predict_flags(run_cli, tmp_path):
    stream = sps(width=2, height=3, frame_only=False, mbaff=True)+pps(bipred=2)
    for first in range(6):
        b = header(first=first, frame_only=False, deblock=0).u(0)
        stream += nal(5, pcm(pcm(b)).bytes())
    b = header(kind=0, idr=False, frame=1, poc=4, frame_only=False).ue(12)
    stream += nal(1, b.bytes())
    b = header(kind=1, idr=False, frame=2, poc=2, ref=0, frame_only=False).ue(12)
    stream += nal(1, b.bytes(), ref=0)
    r = decode(run_cli, tmp_path, stream, flat_frame(32, 96)*3,
               ("-threads", "3", "-thread_type", "slice", "-err_detect", "explode"))
    assert r.stderr == ""


def test_cabac_mbaff_bottom_macroblock_fails_prediction(run_cli, tmp_path):
    good = nal(5, pcm(pcm(header(frame_only=False).u(0))).bytes())
    c = Cabac(0).bin(11, 1).bin(11, 0).bin(70, 1)
    c.bin(14, 1).bin(17, 0)
    for _ in range(16):
        c.bin(68, 0).bin(69, 0).bin(69, 0).bin(69, 0)
    c.bin(64, 0)
    for ctx in (73, 74, 75, 76):
        c.bin(ctx, 0)
    c.bin(77, 0)
    bad = nal(1, cabac_slice(header(kind=0, idr=False, frame=1, poc=2,
                                    frame_only=False, cabac=True), c))
    r = packets_cli(run_cli, tmp_path, [[good], [pps(cabac=True), bad], [pps(), good]],
                    params=(sps(frame_only=False, mbaff=True), pps()), height=32,
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "top block unavailable for requested intra mode" in r.stderr
    assert "2 frames decoded; 1 decode errors" in r.stderr

# ---- targeted: h264_slice__h264_slice_header_parse_and2 ----
# Exercise slice initialization and the CLI guards on its input states.
@pytest.mark.parametrize("depth", [8, 9, 10, 12, 14])
def test_supported_slice_initialization(run_cli, tmp_path, depth):
    stream = sps(depth=depth) + pps()
    stream += nal(5, pcm(header(), depth=depth).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(depth=depth),
                    ("-err_detect", "explode"))
    assert result.stderr == ""


@pytest.mark.parametrize("bad,message", [
    (nal(7, Bits().u(100, 8).u(0, 8).u(30, 8).ue(0).ue(1)
         .ue((1 << 31) - 1).ue((1 << 31) - 1).bytes()),
     "illegal bit depth value"),
    (sps(depth=15), "illegal bit depth value (15, 15)"),
    (sps(depth=11) + pps(), "Unimplemented luma bit depth=11"),
    (sps(depth=13) + pps(), "Unimplemented luma bit depth=13"),
    (sps(crop=(0, 8, 0, 0)), "crop values invalid 0 8 0 0 / 16 16"),
    (sps(crop=(0, 0, 0, 8)), "crop values invalid 0 0 0 8 / 16 16"),
    (pps(sid=1), "sps_id 1 out of range"),
])
def test_invalid_parameters_recover_before_slice_initialization(
        run_cli, tmp_path, bad, message):
    stream = bad + sps() + pps() + nal(5, pcm(header()).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(),
                    ("-loglevel", "debug"))
    assert message in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


def test_container_dimensions_and_sps_dimensions(run_cli, tmp_path):
    source = tmp_path / "dimensions.mkv"
    output = tmp_path / "dimensions.yuv"
    source.write_bytes(matroska([[nal(5, pcm(header()).bytes())]],
                               width=16, height=16))
    result = run_cli("-hide_banner", "-loglevel", "error", "-threads", "1",
                     "-err_detect", "explode", "-i", str(source),
                     "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo",
                     str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == flat_frame()


def test_container_with_width_but_no_height_is_rejected(run_cli, tmp_path):
    source = tmp_path / "missing-height.mkv"
    source.write_bytes(matroska([[nal(5, pcm(header()).bytes())]],
                               width=16, height=0))
    result = run_cli("-hide_banner", "-loglevel", "error", "-i", str(source),
                     "-f", "null", "-")
    assert result.exit_code != 0
    assert "Invalid coded dimensions 16x0" in result.stderr


@pytest.mark.parametrize("threads,thread_type,chunks", [
    (1, "frame", False), (3, "slice", False), (3, "frame", True),
])
def test_duplicate_idrs_are_diagnosed(run_cli, tmp_path, threads, thread_type, chunks):
    # CHUNKS disables frame threading even when requested by the caller.
    picture = nal(5, pcm(header()).bytes())
    options = ("-threads", str(threads), "-thread_type", thread_type)
    if chunks:
        options += ("-flags2", "+chunks")
    result = packet_cli(run_cli, tmp_path, [[picture, picture], [picture]],
                        options=options)
    assert result.exit_code == 0, result.stderr
    assert "Broken frame packetizing" in result.stderr
    assert "1 frames decoded; 1 decode errors" in result.stderr


def test_frame_threads_copy_initialized_parameters(run_cli, tmp_path):
    picture = nal(5, pcm(header()).bytes())
    result = packet_cli(run_cli, tmp_path, [[picture], [picture]],
                        options=("-threads", "3", "-thread_type", "frame"))
    assert result.exit_code == 0, result.stderr
    assert "2 frames decoded; 0 decode errors" in result.stderr

# ---- targeted: h264_ps__ff_h264_decode_seq_parameter_set_and2 ----
# Exercise H.264 parameter-set branches using real ffmpeg CLI decodes.
def test_out_of_range_sps_id_recovers_with_valid_parameter_sets(run_cli, tmp_path):
    # Code 35 hits the 9-bit Golomb table's out-of-range sentinel, 32.
    stream = sps(sid=35) + sps() + pps()
    stream += nal(5, pcm(header()).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame())
    assert "sps_id 32 out of range" in result.stderr


@pytest.mark.parametrize("constraints", [0, 0x80])
def test_extended_profile_pps_debug_flags(run_cli, tmp_path, constraints):
    stream = sps(profile=88, constraints=constraints)
    stream += pps(extra=True, deblock=False, constrained=True)
    stream += nal(5, pcm(header(deblock=None)).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(),
        ("-debug", "pict", "-loglevel", "debug"),
    )
    lines = [line for line in result.stderr.splitlines() if "pps:0 sps:0" in line]
    assert lines, result.stderr
    assert all("CONSTR" in line and "LPAR" not in line for line in lines)
    skipped = "Current profile doesn't provide more RBSP data in PPS, skipping"
    assert (skipped in result.stderr) == bool(constraints)


def test_truncated_sps_is_accepted_on_complete_nal_retry(run_cli, tmp_path):
    # End exactly at pic_height_in_map_units_minus1, omitting both the
    # remaining SPS flags and rbsp_stop_one_bit. The decoder retries the
    # complete NAL with ignore_truncation enabled and defaults to fields.
    bits = Bits().u(66, 8).u(0, 8).u(30, 8).ue(0)
    bits.ue(0).ue(0).ue(0).ue(0).u(1).ue(0).ue(0)
    stream = nal(7, bits.bytes(stop=False)) + pps()
    stream += nal(5, pcm(pcm(header(frame_only=False))).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(16, 32),
        ("-loglevel", "debug"),
    )
    assert "Overread SPS by 6 bits" in result.stderr
    assert "SPS decoding failure, trying again with the complete NAL" in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr


def test_empty_vui_uses_truncation_tolerance(run_cli, tmp_path):
    stream = sps(profile=66, vui="") + pps()
    stream += nal(5, pcm(header()).bytes())
    result = decode(
        run_cli, tmp_path, stream, flat_frame(),
        ("-loglevel", "debug", "-debug", "pict"),
    )
    assert "Overread VUI" in result.stderr
    assert "1 frames decoded; 0 decode errors" in result.stderr

# ---- targeted: h264dec__decode_nal_units_and2 ----
# Exercise H.264 packet and partition handling through the ffmpeg CLI.
def run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path, packets, *, params=None, options=()):
    src = tmp_path / "input.mkv"
    src.write_bytes(matroska(packets, params=params))
    return run_cli("-hide_banner", "-loglevel", "debug", "-threads", "1",
                   *options, "-i", str(src), "-f", "null", "-")


def test_redundant_partition_a_is_not_queued(run_cli, tmp_path):
    good = nal(5, pcm(header(redundant=True)).bytes())
    redundant = header(idr=False, redundant=True)
    prefix = Bits().ue(0).ue(2).ue(0).u(0, 4).u(0, 4).s
    # Replace redundant_pic_cnt=0 with 1, leaving the slice header intact.
    redundant.s = (redundant.s[:len(prefix)] + Bits().ue(1).s
                   + redundant.s[len(prefix) + 1:])
    redundant.ue(0)  # slice_id for partition A
    r = run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path,
                    [[good, nal(2, redundant.bytes())]],
                    params=(sps(), pps(redundant=True)),
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr


def test_partition_lookahead_stops_at_filler(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    # A skipped P macroblock needs no residual B/C partition.
    a = header(kind=0, idr=False, frame=1, poc=2).ue(0).ue(1)
    r = run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path,
                    [[good], [nal(2, a.bytes()), nal(12, b"\xff\x80", ref=0)]],
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "2 frames decoded; 0 decode errors" in r.stderr


def test_pending_slice_error_is_concealed_without_explode(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad = nal(1, header(idr=False, frame=1, poc=2).ue(99).bytes())
    # One queued slice remains below the three-context execution threshold.
    r = run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path, [[good], [bad], [good]],
                    options=("-threads", "3", "-thread_type", "slice",
                             "-err_detect", "0"))
    assert r.exit_code == 0, r.stderr
    assert "error while decoding MB 0 0" in r.stderr
    assert "3 frames decoded; 0 decode errors" in r.stderr


def test_filler_packet_after_damaged_picture_has_no_current_picture(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad = nal(1, header(idr=False, frame=1, poc=2).ue(99).bytes())
    r = run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path,
                    [[good], [bad], [nal(12, b"\xff\x80", ref=0)], [good]],
                    options=("-err_detect", "0"))
    assert r.exit_code == 0, r.stderr
    assert "error while decoding MB 0 0" in r.stderr
    assert "no frame!" in r.stderr
    assert "3 frames decoded; 1 decode errors" in r.stderr


def test_initial_nonintra_idr_is_rejected_before_picture_parameters(run_cli, tmp_path):
    good = nal(5, pcm(header()).bytes())
    bad = nal(5, header(kind=1).ue(1).bytes())
    r = run_packets_h264dec__decode_nal_units_and2(run_cli, tmp_path, [[bad], [good]],
                    options=("-err_detect", "explode"))
    assert r.exit_code == 0, r.stderr
    assert "A non-intra slice in an IDR NAL unit." in r.stderr
    assert "1 frames decoded; 1 decode errors" in r.stderr

# ---- targeted: h264_sei__ff_h264_sei_decode ----
# Exercise H.264 SEI payload boundaries through the ffmpeg CLI.
@pytest.mark.parametrize("payload", [b"", b"\x02", b"\x01\x00\x00\x64"])
def test_sei_payload_bounds_preserve_picture(run_cli, tmp_path, payload):
    stream = sps() + pps() + sei(56, payload)
    stream += nal(5, pcm(header()).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame(),
                    ("-loglevel", "debug", "-debug", "green_metadata"))
    kind = payload[0] if payload else 0
    assert f"green_metadata_type: {kind}" in result.stderr


@pytest.mark.parametrize("payload", [b"", b"\x80"])
def test_empty_sei_nal_preserves_picture(run_cli, tmp_path, payload):
    # A header-only NAL still has a non-NULL bit-reader buffer; removing
    # rbsp_trailing_bits leaves zero bytes for the SEI parser.
    stream = sps() + pps() + nal(6, payload, ref=0)
    stream += nal(5, pcm(header()).bytes())
    decode(run_cli, tmp_path, stream, flat_frame())


@pytest.mark.parametrize("declared_size", [10, 268435392, 268435456, 2147483648])
def test_oversized_sei_declaration_rejected_before_payload_init(
        run_cli, tmp_path, declared_size):
    # Extended size fields can declare a payload outside init_get_bits8's
    # range without allocating it. The SEI truncation guard must reject it.
    size_field = b"\xff" * (declared_size // 255)
    size_field += bytes([declared_size % 255])
    message = nal(6, b"\x38" + size_field + b"\x02\x80", ref=0)
    stream = sps() + pps() + message + nal(5, pcm(header()).bytes())
    result = decode(run_cli, tmp_path, stream, flat_frame())
    # The diagnostic uses %d even though the parsed size is unsigned.
    logged_size = declared_size if declared_size < (1 << 31) else declared_size - (1 << 32)
    assert f"SEI type 56 size {logged_size} truncated at 1" in result.stderr

# ---- targeted: h264_sei__decode_buffering_period ----
# Buffering-period SEI rejection exercised through the ffmpeg CLI.
def test_buffering_period_rejects_out_of_range_sps(run_cli, tmp_path):
    # ue(35) starts with the nine-bit prefix 000001001. The constrained
    # Golomb lookup returns the out-of-range sentinel 32 for this prefix.
    # ue(32), in contrast, shares ue(31)'s prefix and returns 31.
    stream = sps() + pps() + sei(0, Bits().ue(35).bytes())
    stream += nal(5, pcm(header()).bytes())

    result = decode(run_cli, tmp_path, stream, flat_frame())
    assert "non-existing SPS 32 referenced in buffering period" in result.stderr
