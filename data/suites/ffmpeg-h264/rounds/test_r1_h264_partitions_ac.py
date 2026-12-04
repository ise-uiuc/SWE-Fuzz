import struct

import pytest

from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_cabac import Cabac, cabac_slice
from test_r1_h264_residual import cavlc, residual_cabac


@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2) for d in (8, 10, 12)])
@pytest.mark.parametrize("level", [1, -1, 16])
def test_chroma_ac_lossless(run_cli, tmp_path, coding, chroma, depth, level):
    b = header(qp_delta=-26-6*(depth-8))
    if coding == "cavlc":
        b.ue(11).ue(0).se(0)
        cavlc(b, {})
        for _ in range(2):
            cavlc(b, {}, maxcoeff=4*chroma)
        for _ in range(2):
            cavlc(b, {0: level}, maxcoeff=15)
            for _ in range(4*chroma-1):
                cavlc(b, {}, maxcoeff=15)
        payload = b.bytes()
    else:
        c = Cabac(qp=0)
        c.bin(3, 1).terminate(0).bin(6, 0).bin(7, 1).bin(8, 1).bin(9, 1).bin(10, 0)
        c.bin(64, 0).bin(60, 0).bin(88, 0).bin(100, 0).bin(100, 0)
        for _ in range(2):
            residual_cabac(c, {0: level}, cat=4, ctx=104, maxcoeff=15)
            for ctx in ([104, 104, 101] + ([102, 101, 102, 101] if chroma == 2 else [])):
                c.bin(ctx, 0)
        payload = cabac_slice(b, c)
    stream = sps(chroma=chroma, depth=depth, bypass=True, profile=244) + pps(cabac=coding == "cabac")
    stream += nal(5, payload)
    expected = bytearray(flat_frame(chroma=chroma, depth=depth))
    size = 1 if depth == 8 else 2
    for start in (256, 256+64*chroma):
        value = (1 << (depth-1)) + level
        expected[(start+1)*size:(start+2)*size] = bytes([value]) if size == 1 else struct.pack("<H", value)
    decode(run_cli, tmp_path, stream, bytes(expected), ("-err_detect", "explode"))


@pytest.mark.parametrize("partition", ["intra", "inter"])
@pytest.mark.parametrize("options", [(), ("-threads", "2", "-thread_type", "frame"), ("-bug", "0")])
def test_data_partitioned_slice(run_cli, tmp_path, partition, options):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    if partition == "intra":
        a = header(idr=False, frame=1, poc=2).ue(0).ue(25).align()
        b = Bits().ue(0).align()
        for _ in range(384):
            b.u(128, 8)
        stream += nal(2, a.bytes()) + nal(3, b.bytes())
    else:
        # P macroblock with CBP=1; residual belongs to partition C.
        a = header(kind=0, idr=False, frame=1, poc=2).ue(0)
        a.ue(0).ue(0).se(0).se(0).ue(2).se(0)
        c = Bits().ue(0)
        for _ in range(4):
            cavlc(c, {})
        stream += nal(2, a.bytes()) + nal(4, c.bytes())
    decode(run_cli, tmp_path, stream, flat_frame()*2, options + ("-err_detect", "explode"))


@pytest.mark.parametrize("bad,message", [
    (nal(3, Bits().ue(1).bytes()), "Slice data partition B does not match the preceding partition A"),
    (b"", "Missing slice data partition B"),
])
def test_partition_diagnostics(run_cli, tmp_path, bad, message):
    stream = sps() + pps() + nal(5, pcm(header()).bytes())
    a = header(idr=False, frame=1, poc=2).ue(0).ue(25).bytes()
    stream += nal(2, a) + bad + nal(9, b"\xf0", ref=0)
    stream += nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame()*2, ("-loglevel", "debug", "-err_detect", "explode"))
    assert message in r.stderr


@pytest.mark.parametrize("cabac,options,message", [
    (True, (), "Data partitioning requires CAVLC"),
    (False, ("-flags2", "+chunks"), "Decoding in chunks is not supported for partitioned slices"),
])
def test_partition_restrictions(run_cli, tmp_path, cabac, options, message):
    stream = sps() + pps(cabac=cabac)
    stream += nal(2, header(idr=False).ue(0).ue(25).bytes())
    stream += nal(9, b"\xf0", ref=0) + sps() + pps() + nal(5, pcm(header()).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(), options + ("-err_detect", "explode"))
    assert message in r.stderr
