import struct

import pytest

from test_r1_roundtrip import ok, pixels


def dds(payload, fourcc=b"DXT1", bits=0, flags=4, masks=(0, 0, 0, 0), dxgi=None, width=4, height=4, caps2=0, depth=0):
    header = [124, 0x1007, height, width, len(payload), depth, 1] + [0] * 11
    header += [32, flags, int.from_bytes(b"DX10" if dxgi is not None else fourcc, "little"), bits, *masks, 0x1000, caps2, 0, 0, 0]
    b = b"DDS " + struct.pack("<31I", *header)
    if dxgi is not None:
        b += struct.pack("<5I", dxgi, 3, 0, 1, 0)
    return b + payload + bytes(16)


@pytest.mark.parametrize("mode", range(8))
@pytest.mark.parametrize("variant", range(4))
def test_dds_bc7_modes(run_cli, tmp_path, mode, variant):
    partition_bits = [4, 6, 6, 6, 0, 0, 0, 6][mode]
    block = 1 << mode
    if partition_bits:
        block |= (variant * 3) << (mode + 1)
    elif mode in (4, 5):
        block |= variant << (mode + 1)  # channel rotation
        if mode == 4:
            block |= (variant % 2) << (mode + 3)
    path = tmp_path / "bc7.dds"
    path.write_bytes(dds(block.to_bytes(16, "little"), dxgi=98))
    assert pixels(run_cli, path, tmp_path) == bytes(48)


@pytest.mark.parametrize("fourcc,dxgi", [(b"ATI2", None), (b"BC5U", None), (b"DX10", 83)])
@pytest.mark.parametrize("a,b,index", [(255, 0, 0), (255, 0, 2), (0, 255, 6), (0, 255, 7), (0, 255, 3)])
def test_dds_bc5_interpolation(run_cli, tmp_path, fourcc, dxgi, a, b, index):
    packed = sum(index << (i * 3) for i in range(16)).to_bytes(6, "little")
    block = bytes([a, b]) + packed
    path = tmp_path / "bc5.dds"
    path.write_bytes(dds(block * 2, fourcc=fourcc, dxgi=dxgi))
    mode = 6 if a > b else 4
    table = [a, b] + [int(((mode - i) * a + (i + 1) * b) / (mode + 1)) for i in range(mode)]
    if mode == 4:
        table += [0, 255]
    assert pixels(run_cli, path, tmp_path) == bytes([table[index], table[index], 0]) * 16


@pytest.mark.parametrize("fourcc", [b"DXT1", b"DXT3", b"DXT5"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("index", range(4))
def test_dds_dxt_color_tables(run_cli, tmp_path, fourcc, reverse, index):
    c0, c1 = (0, 0xffff) if reverse else (0xffff, 0)
    color = struct.pack("<HHI", c0, c1, index * 0x55555555)
    if fourcc == b"DXT3":
        color = b"\xff" * 8 + color
    elif fourcc == b"DXT5":
        color = bytes([255, 0]) + bytes(6) + color
    path = tmp_path / "dxt.dds"
    path.write_bytes(dds(color, fourcc=fourcc))
    table = [0, 255, 127, 0] if reverse else [255, 0, 170, 85]
    if reverse and fourcc != b"DXT1":
        table = [0, 255, 85, 170]
    assert pixels(run_cli, path, tmp_path) == bytes([table[index]]) * 48


@pytest.mark.parametrize("flags,bits,masks,pixel,expected", [
    (0x40, 8, (255, 0, 0, 0), b"\xff", (255, 255, 255)),
    (0x20000, 8, (255, 0, 0, 0), b"\xff", (255, 255, 255)),
    (0x40, 16, (0xf800, 0x7e0, 31, 0), b"\x00\xf8", (255, 0, 0)),
    (0x41, 16, (0x7c00, 0x3e0, 31, 0x8000), b"\x00\xfc", (255, 0, 0)),
    (0x41, 16, (255, 0, 0, 0xff00), b"\xff\xff", (255, 255, 255)),
    (0x40, 24, (255, 0xff00, 0xff0000, 0), b"\xff\0\0", (255, 0, 0)),
    (0x40, 24, (0xff0000, 0xff00, 255, 0), b"\0\0\xff", (255, 0, 0)),
    (0x40, 32, (0xff0000, 0xff00, 255, 0), b"\0\0\xff\0", (255, 0, 0)),
    (0x41, 32, (0xff0000, 0xff00, 255, 0xff000000), b"\0\0\xff\xff", (255, 0, 0)),
    (2, 8, (0, 0, 0, 255), b"\xff", (255, 255, 255)),
])
def test_dds_uncompressed_masks(run_cli, tmp_path, flags, bits, masks, pixel, expected):
    path = tmp_path / "raw.dds"
    path.write_bytes(dds(pixel * 16, flags=flags, bits=bits, masks=masks, fourcc=bytes(4)))
    assert pixels(run_cli, path, tmp_path) == bytes(expected) * 16


@pytest.mark.parametrize("dxgi,pixel", [(61, b"\xff"), (85, b"\xff\xff"), (86, b"\xff\xff"), (87, b"\xff" * 4), (28, b"\xff" * 4), (24, b"\xff" * 4), (88, b"\xff" * 4), (71, struct.pack("<HHI", 0xffff, 0, 0)), (74, b"\xff" * 8 + struct.pack("<HHI", 0xffff, 0, 0)), (77, b"\xff\0" + bytes(6) + struct.pack("<HHI", 0xffff, 0, 0))])
def test_dds_dx10_formats(run_cli, tmp_path, dxgi, pixel):
    path = tmp_path / "dx10.dds"
    path.write_bytes(dds(pixel if dxgi in (71, 74, 77) else pixel * 16, dxgi=dxgi))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 48


@pytest.mark.parametrize("caps2,depth,count", [(0xfe00, 0, 6), (0x200000, 3, 3)])
def test_dds_cube_and_volume(run_cli, tmp_path, caps2, depth, count):
    path = tmp_path / "faces.dds"
    block = struct.pack("<HHI", 0xf800, 0, 0)
    path.write_bytes(dds(block * count, caps2=caps2, depth=depth))
    assert ok(run_cli, "identify", "-format", "%w,%h;", path).stdout == "4,4;" * count
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 16 * count


def viff(storage=1, bands=1, endian=">", map_storage=0, scheme=0, values=None):
    fields = [2, 2, 0, 0, 0, 8, 8, 1, 0, 1, bands, storage, 0, scheme, map_storage, 3 if scheme else 0, 2 if scheme else 0, 0, 0, 0, 15 if bands >= 3 else 0]
    b = bytes([0xab, 1, 1, 3, 4 if endian == "<" else 2]) + bytes(3)
    b += b"VIFF test comment\0".ljust(512, b"\0") + struct.pack(endian + "21I", *fields) + bytes(420)
    pack = {0: "B", 1: "B", 2: "h", 4: "i", 5: "f", 9: "d"}
    if scheme:
        mp = {1: "B", 2: "h", 4: "i", 5: "f", 7: "d"}[map_storage]
        b += struct.pack(endian + mp * 6, 0, 255, 0, 255, 0, 255)
    if values is None:
        values = [1 if scheme else 255] * (4 * bands)
    b += struct.pack(endian + pack[storage] * len(values), *values)
    return b


@pytest.mark.parametrize("storage", [1, 2, 4, 5, 9])
@pytest.mark.parametrize("bands", [1, 3, 4])
@pytest.mark.parametrize("endian", ["<", ">"])
def test_viff_numeric_storage(run_cli, tmp_path, storage, bands, endian):
    path = tmp_path / "numeric.viff"
    path.write_bytes(viff(storage, bands, endian))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12
    assert ok(run_cli, "identify", "-format", "%w,%h,%c", path).stdout == "2,2,VIFF test comment"


@pytest.mark.parametrize("map_storage", [1, 2, 4, 5, 7])
@pytest.mark.parametrize("scheme", [1, 3])
@pytest.mark.parametrize("endian", ["<", ">"])
def test_viff_colormap_storage(run_cli, tmp_path, map_storage, scheme, endian):
    path = tmp_path / "map.viff"
    path.write_bytes(viff(endian=endian, map_storage=map_storage, scheme=scheme))
    # The VIFF colormap swap switch has no double-precision case.
    expected = 0 if map_storage == 7 and endian == ">" else 255
    assert pixels(run_cli, path, tmp_path) == bytes([expected]) * 12


def bmp(bits=8, compression=0, header_size=40, raster=None, topdown=False):
    w, h = 4, 2
    if raster is None:
        raster = bytes(4 * h)
    palette = bytes(4 * (1 << bits)) if bits <= 8 else b""
    if palette:
        palette = bytes(4) + b"\0\0\xff\0" + palette[8:]
    if header_size == 12:
        hdr = struct.pack("<IHHHH", 12, w, h, 1, bits)
        palette = b"".join(palette[i:i + 3] for i in range(0, len(palette), 4))
    else:
        hdr = struct.pack("<IiiHHIIIIII", header_size, w, -h if topdown else h, 1, bits, compression, len(raster), 2835, 2835, 0, 0)
        hdr += bytes(header_size - 40)
    offset = 14 + len(hdr) + len(palette)
    return b"BM" + struct.pack("<III", offset + len(raster), 0, offset) + hdr + palette + raster


@pytest.mark.parametrize("header_size", [12, 40, 64, 78, 108, 124])
@pytest.mark.parametrize("bits", [1, 4, 8, 24])
def test_bmp_header_versions(run_cli, tmp_path, header_size, bits):
    path = tmp_path / "header.bmp"
    path.write_bytes(bmp(bits=bits, header_size=header_size, raster=bytes(24 if bits == 24 else 8)))
    assert pixels(run_cli, path, tmp_path) == bytes(24)


@pytest.mark.parametrize("bits,compression,raster", [
    (8, 1, b"\x04\x01\0\0\x04\x01\0\0\0\1"),
    (8, 1, b"\0\4\1\1\1\1\0\0\0\4\1\1\1\1\0\0\0\1"),
    (4, 2, b"\x04\x11\0\0\x04\x11\0\0\0\1"),
    (4, 2, b"\0\4\x11\x11\0\0\0\4\x11\x11\0\0\0\1"),
])
def test_bmp_rle_literal_and_repeat(run_cli, tmp_path, bits, compression, raster):
    path = tmp_path / "rle.bmp"
    path.write_bytes(bmp(bits, compression, raster=raster))
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 8


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("prefix", ["standard", "ole", "bare"])
def test_pict_opcode_skipping(run_cli, tmp_path, version, prefix):
    s = lambda *v: struct.pack(">" + "H" * len(v), *v)
    rect = s(0, 0, 2, 4)
    b = bytearray(s(0) + rect + (b"\x11\x01" if version == 1 else b"\0\x11\x02\xff"))
    def opcode(code, data=b""):
        if version == 2 and len(b) % 2:
            b.extend(b"\0")
        b.extend(bytes([code]) if version == 1 else s(code))
        b.extend(data)
    opcode(0)
    opcode(1, s(10) + rect)
    opcode(1, s(6) + bytes(4))
    opcode(0x1b, s(0xffff, 0, 0))
    for code in range(0x70, 0x78):
        opcode(code, s(6) + bytes(4))
    opcode(0x12, s(2) + bytes(13))
    opcode(0xa0, s(1))
    opcode(0xa1, s(123, 4) + b"abcd")
    if version == 2:
        opcode(0x0c00, bytes(24))
        opcode(0x8000)
        opcode(0x0100, bytes(2))
        opcode(0x8100, s(4) + bytes(4))
        opcode(0x8200, struct.pack(">I", 0))
    opcode(0xb0)
    opcode(0xd0, s(4) + bytes(4))
    opcode(0xff)
    if prefix == "bare":
        # ReadPICTImage forms the size from char bytes: keep both below 128.
        b += bytes((-len(b)) % 256)
        b[:2] = s(len(b))
    elif prefix == "ole":
        b = b"PICT" + b
    else:
        b = bytes(512) + b
    path = tmp_path / "opcodes.pict"
    path.write_bytes(b)
    assert ok(run_cli, "PICT:" + str(path), "-format", "%w,%h", "info:").stdout == "4,2"
