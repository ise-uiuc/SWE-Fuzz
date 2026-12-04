import struct
import zlib

import pytest

from test_r1_roundtrip import ok, pixels


def xcf(version=0, gray=False, compression=1, mode=0, packet="repeat", opacity=255, visible=1):
    b = bytearray(b"gimp xcf file\0" if version == 0 else f"gimp xcf v{version:03d}\0".encode())
    u = lambda *v: struct.pack(">" + "I" * len(v), *v)
    off = lambda v: struct.pack(">Q" if version >= 4 else ">I", v)
    def prop(kind, data):
        return u(kind, len(data)) + data
    b += u(2, 2, int(gray))
    if version >= 4:
        b += u(0 if version == 4 else 150)
    b += prop(17, bytes([compression])) + prop(19, struct.pack(">ff", 72, 96))
    for kind in (18, 21, 23, 999):
        b += prop(kind, b"abcd")
    b += prop(20, u(42)) + prop(22, u(1)) + prop(0, b"")
    slot = len(b)
    b += off(0) * 3
    b[slot:slot + len(off(0))] = off(len(b))
    b += u(2, 2, 2 if gray else 1, 6) + b"Layer\0"
    for kind, value in ((2, 0), (5, 0), (6, opacity), (7, mode), (8, visible), (9, 1), (10, 1), (11, 0), (12, 0), (13, 0), (20, 1)):
        b += prop(kind, b"" if kind == 2 else u(value))
    b += prop(15, u(0, 0)) + prop(21, b"abcd") + prop(777, bytes(20)) + prop(0, b"")
    b += off(len(b) + 2 * len(off(0))) + off(0)
    channels = [255] if gray else [255, 0, 0, 255]
    b += u(2, 2, len(channels)) + off(len(b) + 12 + len(off(0)) + 4) + u(0)
    b += u(2, 2) + off(len(b) + 8 + 2 * len(off(0))) + off(0)
    if compression == 0:
        tile = bytes(channels) * 4
    elif packet == "literal":
        tile = b"".join(bytes([252]) + bytes([v]) * 4 for v in channels)
    elif packet == "long_literal":
        tile = b"".join(bytes([128, 0, 4]) + bytes([v]) * 4 for v in channels)
    elif packet == "long_repeat":
        tile = b"".join(bytes([127, 0, 4, v]) for v in channels)
    else:
        tile = b"".join(bytes([3, v]) for v in channels)
    b += tile + bytes(24576 - len(tile))
    return bytes(b)


@pytest.mark.parametrize("version", [0, 4, 6, 11])
@pytest.mark.parametrize("gray", [False, True])
@pytest.mark.parametrize("compression,packet", [(0, "raw"), (1, "repeat"), (1, "literal"), (1, "long_repeat"), (1, "long_literal")])
def test_xcf_tiles_and_properties(run_cli, tmp_path, version, gray, compression, packet):
    path = tmp_path / "layers.xcf"
    path.write_bytes(xcf(version, gray, compression, packet=packet))
    assert ok(run_cli, "identify", "-format", "%w,%h,%l", path).stdout == "2,2,Layer"
    assert pixels(run_cli, path, tmp_path) == bytes([255, 255 if gray else 0, 255 if gray else 0]) * 4


@pytest.mark.parametrize("mode", list(range(23)) + list(range(28, 45)))
def test_xcf_blend_modes(run_cli, tmp_path, mode):
    path = tmp_path / "blend.xcf"
    path.write_bytes(xcf(mode=mode, opacity=128, visible=mode % 2))
    assert ok(run_cli, path, "-format", "%w,%h,%l", "info:").stdout == "2,2,Layer"


@pytest.mark.parametrize("compression,message", [(2, "ZipCompressNotSupported"), (3, "FractalCompressNotSupported"), (7, "UnrecognizedImageCompression")])
def test_xcf_unsupported_compression(run_cli, tmp_path, compression, message):
    path = tmp_path / "compression.xcf"
    path.write_bytes(xcf(compression=compression))
    result = run_cli("identify", str(path))
    assert result.exit_code == 1
    assert message in result.stderr


def dcm(depth=8, samples=1, planar=0, explicit=True, big=False, frames=1, mono="MONOCHROME2", extra=False):
    endian = ">" if big else "<"
    def tag(group, element, vr, data, meta=False):
        order = "<" if meta else endian
        head = struct.pack(order + "HH", group, element)
        if len(data) % 2:
            data += b"\0" if vr in ("UI", "OB", "OW") else b" "
        if explicit or meta:
            head += vr.encode()
            head += b"\0\0" + struct.pack(order + "I", len(data)) if vr in ("OB", "OW", "SQ", "UN", "UT") else struct.pack(order + "H", len(data))
        else:
            head += struct.pack(order + "I", len(data))
        return head + data
    def us(element, value):
        return tag(0x28, element, "US", struct.pack(endian + "H", value))
    b = bytes(128) + b"DICM"
    if explicit:
        uid = b"1.2.840.10008.1.2.2" if big else b"1.2.840.10008.1.2.1"
        b += tag(2, 0x10, "UI", uid, True)
    b += tag(0x10, 0x10, "PN", b"Test^Patient")
    b += us(2, samples) + tag(0x28, 4, "CS", mono.encode() if samples == 1 else b"RGB")
    b += us(6, planar) + tag(0x28, 8, "IS", str(frames).encode())
    for element, value in ((0x10, 2), (0x11, 2), (0x100, depth), (0x101, depth), (0x102, depth - 1), (0x103, 0)):
        b += us(element, value)
    if extra:
        for element, value in ((0x1050, "128"), (0x1051, "256"), (0x1052, "0"), (0x1053, "1")):
            b += tag(0x28, element, "DS", value.encode())
        b += tag(0x2050, 0x20, "CS", b"IDENTITY")
        b += tag(0x7777, 1, "UN", b"abcd")
    data = bytes([255]) * (4 * samples * frames * (depth // 8))
    b += tag(0x7fe0, 0x10, "OB" if depth == 8 else "OW", data)
    return b + bytes(16)


@pytest.mark.parametrize("depth", [8, 16])
@pytest.mark.parametrize("explicit,big", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("samples,planar", [(1, 0), (3, 0), (3, 1), (4, 0), (4, 1)])
def test_dicom_native_pixels(run_cli, tmp_path, depth, explicit, big, samples, planar):
    path = tmp_path / "medical.dcm"
    path.write_bytes(dcm(depth, samples, planar, explicit, big))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12
    assert ok(run_cli, "identify", "-ping", "-format", "%w,%h", path).stdout == "2,2"


@pytest.mark.parametrize("options", [[], ["-define", "dcm:display-range=reset"], ["-define", "dcm:window=128x256", "-define", "dcm:rescale=true"], ["-define", "dcm:rescale=false"], ["-define", "dcm:fix-byte-order=true"]])
def test_dicom_window_and_frames(run_cli, tmp_path, options):
    path = tmp_path / "frames.dcm"
    path.write_bytes(dcm(frames=2, extra=True))
    # ReadDCMPixels uses (value-center-0.5)/(width-1)+0.5.
    expected = 254 if "dcm:rescale=true" in options else 255
    assert pixels(run_cli, str(path) + "[1]", tmp_path, *options) == bytes([expected]) * 12
    assert ok(run_cli, "identify", "-format", "%w,%h;", path).stdout == "2,2;2,2;"


def wpg2(depth=8, compression=0, raster=None):
    def record(kind, data):
        assert len(data) < 255
        return bytes([0, kind, 0, len(data)]) + data
    b = struct.pack("<IIBBBBHH", 0x435057FF, 16, 1, 0x16, 2, 0, 0, 0)
    b += record(1, struct.pack("<HHB", 470, 470, 0))
    if depth != 8:
        count = 1 << {1: 1, 2: 2, 3: 4, 4: 8}[depth]
        # Only two explicitly supplied palette colors, expanded by the reader.
        b += record(0x0C, struct.pack("<HH", 0, 2) + bytes([0, 0, 0, 0, 255, 0, 0, 0]))
    if raster is None:
        raster = bytes([255, 0, 0]) * 4 if depth == 8 else bytes(2 * ((2 * {1: 1, 2: 2, 3: 4, 4: 8}[depth] + 7) // 8))
    b += record(0x0E, struct.pack("<HHBB", 2, 2, depth, compression) + raster)
    return b


@pytest.mark.parametrize("depth", [1, 2, 3, 4, 8])
def test_wpg2_uncompressed(run_cli, tmp_path, depth):
    path = tmp_path / "drawing.wpg"
    path.write_bytes(wpg2(depth))
    assert pixels(run_cli, path, tmp_path) == (bytes([255, 0, 0]) if depth == 8 else bytes(3)) * 4
    assert ok(run_cli, "identify", "-ping", "-format", "%w,%h", path).stdout == "2,2"


@pytest.mark.parametrize("raster,color", [(b"\x7d\x03\x83\xff\x00\x00", (255, 0, 0)), (b"\x0b" + bytes([255, 0, 0]) * 4, (255, 0, 0)), (b"\x7f\x0b", (0, 0, 0)), (b"\xff\x0b", (255, 255, 255)), (b"\x7d\x03\x81\xff\x00\x00\xfd\x01", (255, 0, 0)), (b"\x05" + bytes([255, 0, 0]) * 2 + b"\xfe\x00", (255, 0, 0))])
def test_wpg2_rle_tokens(run_cli, tmp_path, raster, color):
    path = tmp_path / "rle.wpg"
    path.write_bytes(wpg2(compression=1, raster=raster))
    assert pixels(run_cli, path, tmp_path) == bytes(color) * 4


@pytest.mark.parametrize("endian", ["<", ">"])
@pytest.mark.parametrize("cell,pack,class_id", [(1, "b", 8), (2, "B", 9), (3, "h", 10), (4, "H", 11), (5, "i", 12), (6, "I", 13), (7, "f", 7), (9, "d", 6), (12, "q", 14), (13, "Q", 15)])
@pytest.mark.parametrize("compressed", [False, True])
def test_mat_v5_numeric_cells(run_cli, tmp_path, endian, cell, pack, class_id, compressed):
    def u(*values):
        return struct.pack(endian + "I" * len(values), *values)
    def element(kind, data):
        return u(kind, len(data)) + data + bytes((-len(data)) % 8)
    flags = element(6, u(class_id, 0))
    dims = element(5, u(4, 4))
    name = struct.pack(endian + "HH", 1, 1) + b"M\0\0\0"
    values = [0] * 16
    raw = struct.pack(endian + pack * 16, *values)
    matrix = element(14, flags + dims + name + element(cell, raw))
    if compressed:
        payload = zlib.compress(matrix)
        matrix = u(15, len(payload)) + payload
    header = b"MATLAB 5.0 MAT-file, deterministic test".ljust(124, b" ") + struct.pack(endian + "H", 0x100) + (b"IM" if endian == "<" else b"MI")
    path = tmp_path / "numeric.mat"
    path.write_bytes(header + matrix)
    out = tmp_path / "result.rgb"
    result = run_cli("MAT:" + str(path), "-depth", "8", "RGB:" + str(out), env={"MAGICK_TMPDIR": str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    assert len(out.read_bytes()) == 4 * 4 * 3
    assert ok(run_cli, "identify", "-format", "%w,%h", "MAT:" + str(path)).stdout == "4,4"


@pytest.mark.parametrize("precision,pack", [(0, "d"), (1, "f"), (2, "H"), (3, "h"), (4, "B"), (5, "B")])
@pytest.mark.parametrize("complex_data", [False, True])
def test_mat_v4(run_cli, tmp_path, precision, pack, complex_data):
    path = tmp_path / "old.mat"
    # ReadMATImageV4 switches on the hundreds digit (HDR.Type[1]).
    path.write_bytes(struct.pack("<IIIII", precision * 100, 4, 4, int(complex_data), 2) + b"M\0" + struct.pack("<" + pack * (32 if complex_data else 16), *([0] * (32 if complex_data else 16))) + bytes(128))
    assert ok(run_cli, "identify", "-ping", "-format", "%w,%h", "MAT:" + str(path) + "[0]").stdout == "4,4"
    assert len(pixels(run_cli, "MAT:" + str(path) + "[0]", tmp_path)) == 4 * 4 * 3
