import struct

import pytest

from test_r1_documents import dcm
from test_r1_roundtrip import ok, pixels
from test_r1_validation import reject


def pcx_image(bits=8, planes=1, width=9, height=2, encoding=0, version=5):
    stride = (width * bits + 7) // 8
    header = struct.pack("<4B6H", 10, version, encoding, bits, 0, 0, width - 1, height - 1, 72, 72)
    header += bytes(48) + bytes([0, planes]) + struct.pack("<4H", stride, 1, width, height) + bytes(54)
    raster = bytes(stride * planes * height)
    return header + raster + b"\x0c" + bytes(768)


@pytest.mark.parametrize("bits,planes", [(1, 1), (1, 2), (1, 3), (1, 5), (1, 6), (2, 1), (2, 2), (4, 1), (8, 1), (8, 2), (8, 5), (8, 6)])
@pytest.mark.parametrize("width", [1, 9, 17])
@pytest.mark.parametrize("version", [0, 5])
def test_pcx_partial_bytes_and_more_planes(run_cli, tmp_path, bits, planes, width, version):
    path = tmp_path / "partial.pcx"
    path.write_bytes(pcx_image(bits, planes, width, version=version))
    # One-plane monochrome ignores the header palette and inverts zero bits.
    expected = 255 if bits == planes == 1 else 0
    assert pixels(run_cli, path, tmp_path) == bytes([expected]) * (width * 2 * 3)


@pytest.mark.parametrize("offset,pack,value,message", [
    (0, "B", 9, "ImproperImageHeader"),
    (3, "B", 0, "ImproperImageHeader"),
    (3, "B", 3, "ImproperImageHeader"),
    (3, "B", 16, "ImproperImageHeader"),
    (4, "H", 10, "ImproperImageHeader"),
    (6, "H", 10, "ImproperImageHeader"),
    (65, "B", 0, "ImproperImageHeader"),
    (65, "B", 7, "ImproperImageHeader"),
    (66, "H", 0, "ImproperImageHeader"),
    (66, "H", 1, "ImproperImageHeader"),
    (66, "H", 65535, "ImproperImageHeader"),
    (8, "H", 65535, "ImproperImageHeader"),
])
def test_pcx_invalid_geometry_and_stride(run_cli, tmp_path, offset, pack, value, message):
    data = bytearray(pcx_image())
    struct.pack_into("<" + pack, data, offset, value)
    path = tmp_path / "invalid.pcx"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("length,message", [(2, "ImproperImageHeader"), (3, "ImproperImageHeader"), (12, "UnexpectedEndOfFile"), (32, "ImproperImageHeader"), (64, "ImproperImageHeader")])
def test_pcx_truncated_header(run_cli, tmp_path, length, message):
    path = tmp_path / "short.pcx"
    path.write_bytes(pcx_image()[:length])
    reject(run_cli, path, message)


@pytest.mark.parametrize("encoding,raster", [(0, b""), (1, b""), (1, b"\xc1"), (1, b"\xc0\x00")])
def test_pcx_truncated_raster(run_cli, tmp_path, encoding, raster):
    path = tmp_path / "short.pcx"
    # Eighteen decoded bytes require no more than 128 bytes in the size check.
    path.write_bytes(pcx_image(encoding=encoding)[:128] + raster)
    reject(run_cli, path, "UnexpectedEndOfFile")


@pytest.mark.parametrize("variant", ["bad-magic", "bad-page", "empty-page", "two-pages", "selected", "ping"])
def test_dcx_page_table(run_cli, tmp_path, variant):
    frame = pcx_image(bits=1)
    offset = 4 + 1024 * 4
    table = [offset, offset + len(frame)] + [0] * 1022
    if variant == "bad-page":
        table[0] = 0xffffffff
    elif variant == "empty-page":
        table[0] = 0
    path = tmp_path / "pages.dcx"
    path.write_bytes(struct.pack("<I", 0 if variant == "bad-magic" else 987654321) + struct.pack("<1024I", *table) + frame * 2)
    if variant in ("bad-magic", "bad-page", "empty-page"):
        reject(run_cli, path, "ImproperImageHeader")
    elif variant == "two-pages":
        assert ok(run_cli, "identify", "-format", "%w,%h;", path).stdout == "9,2;9,2;"
        assert pixels(run_cli, path, tmp_path) == bytes([255]) * 108
    else:
        options = ["-ping"] if variant == "ping" else []
        assert ok(run_cli, "identify", *options, "-format", "%w,%h,%s", str(path) + "[1]").stdout == "9,2,1"


def dicom_tag(group, element, vr, raw, order="<", explicit=True):
    if len(raw) % 2:
        raw += b"\x00"
    head = struct.pack(order + "HH", group, element)
    if not explicit:
        return head + struct.pack(order + "I", len(raw)) + raw
    head += vr.encode()
    if vr in ("OB", "OW", "OF", "SQ", "UN", "UT"):
        head += bytes(2) + struct.pack(order + "I", len(raw))
    else:
        head += struct.pack(order + "H", len(raw))
    return head + raw


@pytest.mark.parametrize("explicit,big", [(False, False), (True, False), (True, True)])
def test_dicom_verbose_numeric_and_text_tags(run_cli, tmp_path, explicit, big):
    order = ">" if big else "<"
    data = dcm(explicit=explicit, big=big)
    offset = data.index(struct.pack(order + "HH", 0x7fe0, 0x10))
    tags = b""
    for i, (vr, raw) in enumerate([
        ("OB", b"\x01\x02"), ("OW", struct.pack(order + "2H", 1, 2)),
        ("US", struct.pack(order + "H", 7)), ("SS", struct.pack(order + "h", -1)),
        ("UL", struct.pack(order + "I", 7)), ("SL", struct.pack(order + "i", -1)),
        ("FL", struct.pack(order + "2f", 1, 2)), ("OF", struct.pack(order + "2f", 3, 4)),
        ("FD", struct.pack(order + "2d", 1, 2)), ("UT", b"text\x00end"),
        ("UN", b""), ("CS", b"AB"), ("OB", b"a"),
    ]):
        tags += dicom_tag(0x7777, 0x100 + i, vr, raw, order, explicit)
    path = tmp_path / "tags.dcm"
    path.write_bytes(data[:offset] + tags + data[offset:])
    result = run_cli("-verbose", str(path), "-format", "%w,%h", "info:")
    assert result.exit_code == 0, result.stderr
    assert "(0x0010,0x0010) Patient's Name: Test^Patient\n" in result.stdout
    assert "(0x7777,0x0109): text.end\n" in result.stdout
    assert result.stdout.endswith("2,2")
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize("bad_length", [0x7fffffff, 1024])
def test_dicom_truncated_tag_value(run_cli, tmp_path, bad_length):
    data = dcm()
    offset = data.index(b"\xe0\x7f\x10\x00")
    tag = struct.pack("<HH", 0x7777, 1) + b"OB\0\0" + struct.pack("<I", bad_length) + bytes(8)
    path = tmp_path / "truncated.dcm"
    path.write_bytes(data[:offset] + tag)
    result = run_cli("identify", "-verbose", str(path))
    assert result.exit_code == 1
    assert "InsufficientImageDataInFile" in result.stderr


def pict_stream(opcode, payload, version=2):
    rect = struct.pack(">4H", 0, 0, 2, 4)
    data = bytearray(bytes(512) + b"\0\0" + rect + (b"\x11\x01" if version == 1 else b"\0\x11\x02\xff"))
    data += bytes([opcode]) if version == 1 else struct.pack(">H", opcode)
    data += payload
    if version == 2 and len(data) % 2:
        data += b"\0"
    data += b"\xff" if version == 1 else b"\0\xff"
    return data


@pytest.mark.parametrize("opcode", [0x12, 0x13, 0x14])
@pytest.mark.parametrize("bits,palette_size", [(8, 0), (16, 0), (32, 0), (8, 7), (8, 8), (8, 251)])
def test_pict_pixmap_pattern_definitions(run_cli, tmp_path, opcode, bits, palette_size):
    s = lambda *v: struct.pack(">" + "H" * len(v), *v)
    u = lambda *v: struct.pack(">" + "I" * len(v), *v)
    pattern = s(1) + bytes(8) + s(2) + s(0, 0, 2, 2)
    pattern += s(0, 0) + u(0, 72 << 16, 96 << 16) + s(0, bits, 1, 8) + u(0, 0, 0)
    pattern += u(0) + s(0, palette_size) + u(0) * (palette_size + 1)
    length = palette_size or (4 if bits == 16 else 2)
    if length < 8:
        pattern += bytes(length * 2)
    else:
        pattern += (s(1) if length > 250 else b"\x01") + b"\0"
        pattern += (s(1) if length > 250 else b"\x01") + b"\0"
    path = tmp_path / "pattern.pict"
    path.write_bytes(pict_stream(opcode, pattern))
    assert pixels(run_cli, "PICT:" + str(path), tmp_path) == bytes(24)
    assert ok(run_cli, "identify", "-format", "%x,%y", "PICT:" + str(path)).stdout == "72,96"


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("opcode,payload,message", [
    (0x12, b"\0\3" + bytes(8), "UnknownPatternType"),
    (0x13, b"\0\1" + bytes(8) + b"\xff\xff", "InsufficientImageDataInFile"),
    (0x01, b"\xff\xff", "InsufficientImageDataInFile"),
    (0x70, b"\xff\xff", "InsufficientImageDataInFile"),
    (0xa1, b"\0\0\xff\xff", "InsufficientImageDataInFile"),
    (0xd0, b"\xff\xff", "InsufficientImageDataInFile"),
])
def test_pict_invalid_opcode_lengths(run_cli, tmp_path, version, opcode, payload, message):
    path = tmp_path / "invalid.pict"
    path.write_bytes(pict_stream(opcode, payload, version))
    reject(run_cli, "PICT:" + str(path), message)
