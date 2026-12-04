import struct

import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac
from test_r2_h264_direct import motion


@pytest.mark.parametrize("anchor_fields,col_fields,cur_fields", [(a, b, c) for a in (False, True) for b in (False, True) for c in (False, True)])
@pytest.mark.parametrize("spatial", [False, True])
@pytest.mark.parametrize("chroma,depth", [(1, 8), (2, 10), (3, 8), (3, 12)])
@pytest.mark.parametrize("mv", [(0, 0), (5, -7)])
def test_field_and_frame_reference_conversion(run_cli, tmp_path, anchor_fields, col_fields, cur_fields, spatial, chroma, depth, mv):
    stream = sps(width=2, height=2, frame_only=False, refs=4, chroma=chroma, depth=depth) + pps(bipred=2)
    for frame, fields in enumerate((anchor_fields, col_fields, cur_fields)):
        for field in (0, 1) if fields else (None,):
            idr = frame == 0 and field in (None, 0)
            b = header(kind=2 if frame == 0 else 0 if frame == 1 else 1,
                       idr=idr, frame=frame, poc=(0, 8, 4)[frame]+(field or 0),
                       frame_only=False, field=field, spatial=spatial, ref=0 if frame == 2 else 3)
            for index in range(4 if fields else 8):
                if frame == 0:
                    pcm(b, chroma=chroma, depth=depth)
                elif frame == 1:
                    motion(b, 0, index % 4, sub=3 if index % 4 == 3 else 0, mv=mv)
                else:
                    motion(b, 1, 3 if index % 3 == 0 else 22, sub=0, mv=mv)
            stream += nal(5 if idr else 1, b.bytes(), ref=0 if frame == 2 else 3)
    decode(run_cli, tmp_path, stream, flat_frame(32, 64, chroma, depth)*3,
           ("-threads", "3", "-thread_type", "frame", "-err_detect", "explode"))


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("mode", ["i16", "i4"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10, 12)])
@pytest.mark.parametrize("bypass", [False, True])
def test_field_scan_residual_reconstruction(run_cli, tmp_path, coding, mode, chroma, depth, bypass):
    stream = sps(frame_only=False, chroma=chroma, depth=depth, bypass=bypass, profile=244)
    stream += pps(cabac=coding == "cabac")
    planes = 3 if chroma == 3 else 1
    for field in (0, 1):
        b = header(frame_only=False, field=field, poc=field,
                   qp_delta=-26-6*(depth-8) if bypass else 0)
        if coding == "cavlc":
            b.ue(3 if mode == "i16" else 0)
            if mode == "i4":
                b.s += "1"*16
            if chroma != 3:
                b.ue(0)
            if mode == "i4":
                b.ue(10 if chroma == 3 else 29)
            b.se(0)
            for _ in range(planes):
                cavlc(b, {0: 16})
                if mode == "i4":
                    for _ in range(3):
                        cavlc(b, {})
            payload = b.bytes()
        else:
            c = Cabac(qp=0 if bypass else 26)
            c.bin(3, mode == "i16")
            if mode == "i16":
                c.terminate(0).bin(6, 0).bin(7, 0).bin(9, 1).bin(10, 0)
            else:
                for _ in range(16):
                    c.bin(68, 1)
            if chroma != 3:
                c.bin(64, 0)
            if mode == "i4":
                for ctx, value in ((73, 1), (73, 0), (73, 0), (76, 0)):
                    c.bin(ctx, value)
                if chroma != 3:
                    c.bin(77, 0)
            c.bin(60, 0)
            for plane in range(planes):
                if mode == "i16":
                    residual_cabac(c, {0: 16}, cat=(0, 6, 10)[plane], ctx=(88, 463, 475)[plane], field=True)
                else:
                    base = (93, 468, 480)[plane]
                    residual_cabac(c, {0: 16}, cat=(2, 8, 12)[plane], ctx=base+3, field=True)
                    c.bin(base+3, 0).bin(base+3, 0).bin(base, 0)
            payload = cabac_slice(b, c)
        stream += nal(5, payload)
    expected = bytearray(flat_frame(16, 32, chroma, depth))
    size = 1 if depth == 8 else 2
    qmul = 13*16*(1 << (6+depth-8))
    dc = (16*qmul+128) >> 8 if mode == "i16" else (16*qmul+32) >> 6
    delta = 16 if bypass else (dc+32) >> 6
    for plane in range(planes):
        # DC prediction propagates the transformed first block's constant
        # value to the following intra blocks in each field.
        for y in range(2 if bypass else 32):
            for x in range(1 if bypass else 16):
                off = (plane*512+y*16+x)*size
                value = (1 << (depth-1))+delta
                expected[off:off+size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))


@pytest.mark.parametrize("sequence", [((0, 0), (1, 0), (1, 1)), ((0, 0), (1, 1), (1, 0)),
                                    ((0, 1), (1, 1), (1, 0))])
@pytest.mark.parametrize("threads", [1, 3])
def test_unmatched_field_then_complementary_pair(run_cli, tmp_path, sequence, threads):
    stream = sps(frame_only=False, refs=4) + pps()
    for index, (frame, field) in enumerate(sequence):
        b = header(idr=index == 0, frame=frame, poc=2*frame+field, frame_only=False, field=field)
        stream += nal(5 if index == 0 else 1, pcm(b).bytes())
    decode(run_cli, tmp_path, stream, flat_frame(16, 32), ("-threads", str(threads), "-err_detect", "explode"))
