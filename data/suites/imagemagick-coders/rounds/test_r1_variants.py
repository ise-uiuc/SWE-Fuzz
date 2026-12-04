import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r1_documents import dcm
from test_r1_validation import reject, sgi_header


@pytest.mark.parametrize("bits", [1, 2, 4, 8, 16, 32])
@pytest.mark.parametrize("region", [False, True])
@pytest.mark.parametrize("width", [8, 65, 2048])
def test_pict_bitmap_and_pixmap(run_cli, tmp_path, bits, region, width):
    s = lambda *v: struct.pack(">" + "H" * len(v), *v)
    u = lambda *v: struct.pack(">" + "I" * len(v), *v)
    rect = s(0, 0, 1, width)
    b = bytes(512) + s(0) + rect + b"\0\x11\x02\xff"
    direct = bits >= 16
    code = (0x9b if region else 0x9a) if direct else (0x99 if region else 0x98)
    row_bytes = (width * bits + 7) // 8
    b += s(code)
    b += s(0, 0, row_bytes) if direct else s(row_bytes | (0x8000 if bits > 1 else 0))
    b += rect
    if bits > 1:
        b += s(0, 0) + u(0, 72 << 16, 72 << 16) + s(16 if direct else 0, bits, 3 if direct else 1, 5 if bits == 16 else 8 if direct else bits) + u(0, 0, 0)
    if 1 < bits < 16:
        b += u(0) + s(0x8000, 1) + s(0, 0xffff, 0, 0) + s(1, 0, 0, 0)
    b += rect * 2 + s(0)
    if region:
        b += s(10) + rect
    raw_size = width * (3 if bits == 32 else 2) if direct else row_bytes
    if row_bytes < 8:
        raster = bytes(raw_size)
    else:
        raster = bytearray()
        units = raw_size // (2 if bits == 16 else 1)
        while units:
            count = min(units, 128)
            if count == 1:
                raster += b"\0" + bytes(2 if bits == 16 else 1)
            else:
                raster += bytes([257 - count]) + bytes(2 if bits == 16 else 1)
            units -= count
        decoded_row_bytes = raw_size if direct else row_bytes
        raster = (s(len(raster)) if decoded_row_bytes > 250 else bytes([len(raster)])) + raster
    b += raster
    if len(b) % 2:
        b += b"\0"
    b += s(0xff)
    path = tmp_path / "bitmap.pict"
    path.write_bytes(b)
    # A bare bitmap tile inherits DirectClass, and its zero pixels remain black.
    expected = (255, 0, 0) if 1 < bits <= 8 else (0, 0, 0)
    assert pixels(run_cli, "PICT:" + str(path), tmp_path) == bytes(expected) * width


@pytest.mark.parametrize("sample_size", [1, 2])
@pytest.mark.parametrize("literal", [False, True])
@pytest.mark.parametrize("order", ["row", "plane"])
def test_sgi_handmade_rle(run_cli, tmp_path, sample_size, literal, order):
    data = sgi_header()[:512]
    data[2] = 1
    data[3] = sample_size
    packet = struct.pack(">HHHH", 0x82, 65535, 65535, 0) if sample_size == 2 and literal else struct.pack(">HHH", 2, 65535, 0) if sample_size == 2 else b"\x82\xff\xff\0" if literal else b"\x02\xff\0"
    offset = 512 + 6 * 8
    indices = list(range(6)) if order == "plane" else [0, 3, 1, 4, 2, 5]
    offsets = [offset + i * len(packet) for i in indices]
    data += struct.pack(">6I", *offsets) + struct.pack(">6I", *([len(packet)] * 6)) + packet * 6
    path = tmp_path / "rle.sgi"
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


def test_sgi_concatenated_frames(run_cli, tmp_path):
    data = sgi_header()
    first = bytes(data[:512]) + bytes([255]) * 12
    second = bytes(data[:512]) + bytes(12)
    path = tmp_path / "frames.sgi"
    path.write_bytes(first + second)
    assert ok(run_cli, "identify", "-format", "%w,%h;", path).stdout == "2,2;2,2;"
    assert pixels(run_cli, str(path) + "[1]", tmp_path) == bytes(12)


@pytest.mark.parametrize("size,palette", [(8, b"\xff"), (15, b"\0\x7c"), (16, b"\0\xfc"), (24, b"\0\0\xff"), (32, b"\0\0\xff\xff")])
@pytest.mark.parametrize("rle", [False, True])
@pytest.mark.parametrize("index", [0, 5])
def test_tga_colormap_variants(run_cli, tmp_path, size, palette, rle, index):
    path = tmp_path / "indexed.tga"
    header = struct.pack("<BBBHHBHHHHBB", 0, 1, 9 if rle else 1, index, 1, size, 0, 0, 2, 2, 8, 32)
    raster = bytes([0x83, index]) if rle else bytes([index]) * 4
    path.write_bytes(header + palette + raster)
    expected = (255, 255, 255) if size == 8 else (255, 0, 0)
    assert pixels(run_cli, path, tmp_path) == bytes(expected) * 4


@pytest.mark.parametrize("depth", [1, 8, 15, 16, 24, 32])
@pytest.mark.parametrize("attributes", [0, 16, 32, 48, 160])
def test_tga_raw_depth_and_interleave(run_cli, tmp_path, depth, attributes):
    path = tmp_path / "depth.tga"
    pixel = {1: b"\xff", 8: b"\xff", 15: b"\xff\x7f", 16: b"\xff\xff", 24: b"\xff" * 3, 32: b"\xff" * 4}[depth]
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 3 if depth <= 8 else 2, 0, 0, 0, 0, 0, 2, 4, depth, attributes)
    path.write_bytes(header + pixel * (4 if depth == 1 else 8))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 24


@pytest.mark.parametrize("depth", [8, 16])
@pytest.mark.parametrize("big", [False, True])
@pytest.mark.parametrize("gray", [False, True])
def test_dicom_palette_maps(run_cli, tmp_path, depth, big, gray):
    data = dcm(depth=depth, big=big)
    order = ">" if big else "<"
    marker = struct.pack(order + "HH", 0x7fe0, 0x10)
    offset = data.index(marker)
    def tag(element, raw, vr=b"OW"):
        head = struct.pack(order + "HH", 0x28, element) + vr
        if vr == b"OW":
            head += bytes(2) + struct.pack(order + "I", len(raw))
        else:
            head += struct.pack(order + "H", len(raw))
        return head + raw
    palette = tag(0x3002, struct.pack(order + "H", 2), b"US")
    if gray:
        palette += tag(0x1200, struct.pack(order + "2H", 0, 65535))
    else:
        for element in (0x1201, 0x1202, 0x1203):
            palette += tag(element, struct.pack(order + "2H", 0, 65535))
    # A second copy reaches the map replacement branches.
    data = data[:offset] + palette * 2 + data[offset:]
    new_offset = data.index(marker)
    raw = bytes(4 * (depth // 8))
    data = data[:new_offset + 12] + raw + bytes(16)
    path = tmp_path / "palette.dcm"
    path.write_bytes(data)
    assert ok(run_cli, "identify", "-format", "%w,%h", path).stdout == "2,2"
    assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize("element,value", [(2, 0), (2, 5), (0x100, 0), (0x100, 33), (0x101, 0), (0x101, 17), (0x3002, 0), (0x3002, 3)])
def test_dicom_invalid_pixel_tags(run_cli, tmp_path, element, value):
    data = bytearray(dcm(extra=True))
    marker = struct.pack("<HH", 0x28, element)
    if element == 0x3002:
        offset = data.index(b"\xe0\x7f\x10\0")
        data[offset:offset] = marker + b"US\x02\0" + struct.pack("<H", value)
    else:
        struct.pack_into("<H", data, data.index(marker) + 8, value)
    path = tmp_path / "invalid.dcm"
    path.write_bytes(data)
    reject(run_cli, path, "ImproperImageHeader")


@pytest.mark.parametrize("variant", ["monochrome1", "inverse", "no-preamble", "sequence", "window"])
def test_dicom_other_document_modes(run_cli, tmp_path, variant):
    data = dcm(extra=True, mono="MONOCHROME1" if variant == "monochrome1" else "MONOCHROME2")
    if variant == "inverse":
        data = data.replace(b"IDENTITY", b"INVERSE ")
    elif variant == "no-preamble":
        data = data[132:]
    elif variant == "sequence":
        offset = data.index(b"\xe0\x7f\x10\0")
        sequence = struct.pack("<HH", 0x0008, 0x1111) + b"SQ\0\0" + bytes([255]) * 4
        sequence += struct.pack("<HHI", 0xfffe, 0xe000, 0xffffffff) + struct.pack("<HHI", 0xfffe, 0xe00d, 0) + struct.pack("<HHI", 0xfffe, 0xe0dd, 0)
        data = data[:offset] + sequence + data[offset:]
    path = tmp_path / "mode.dcm"
    path.write_bytes(data)
    options = ["-define", "dcm:window=128x1", "-define", "dcm:rescale=true"] if variant == "window" else []
    assert pixels(run_cli, "DCM:" + str(path), tmp_path, *options) == bytes([0 if variant in ("monochrome1", "inverse") else 255]) * 12
