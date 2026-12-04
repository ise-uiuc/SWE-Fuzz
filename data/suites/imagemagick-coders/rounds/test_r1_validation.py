import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r1_rasters import bmp, dds, viff
from test_r1_documents import xcf, wpg2
from test_r1_metadata import masked_psd


def reject(run_cli, path, message):
    result = run_cli("identify", str(path))
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("offset,pack,value,message", [
    (0, "4s", b"8BXX", "ImproperImageHeader"), (4, "H", 3, "ImproperImageHeader"),
    (12, "H", 0, "MissingImageChannel"), (12, "H", 57, "MaximumChannelsExceeded"),
    (14, "I", 30001, "WidthOrHeightExceedsLimit"), (18, "I", 30001, "WidthOrHeightExceedsLimit"),
    (22, "H", 7, "ImproperImageHeader"), (24, "H", 2, "ImproperImageHeader"),
    (26, "I", 0xffffffff, "ImproperImageHeader"),
])
def test_psd_invalid_header(run_cli, tmp_path, offset, pack, value, message):
    data = bytearray(masked_psd())
    if offset == 24:
        struct.pack_into(">H", data, 12, 4)
    struct.pack_into(">" + pack, data, offset, value)
    path = tmp_path / "invalid.psd"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("offset,pack,value,message", [
    (14, "I", 13, "ImproperImageHeader"), (18, "i", 0, "NegativeOrZeroImageSize"),
    (18, "i", -1, "NegativeOrZeroImageSize"), (22, "i", 0, "NegativeOrZeroImageSize"),
    (26, "H", 2, "StaticPlanesValueNotEqualToOne"), (28, "H", 3, "UnsupportedBitsPerPixel"),
    (46, "I", 257, "UnrecognizedNumberOfColors"), (30, "I", 2, "UnsupportedBitsPerPixel"),
    (30, "I", 3, "UnsupportedBitsPerPixel"), (30, "I", 99, "UnrecognizedImageCompression"),
    (10, "I", 0, "ImproperImageHeader"), (2, "I", 999999, "ImproperImageHeader"),
])
def test_bmp_invalid_header(run_cli, tmp_path, offset, pack, value, message):
    data = bytearray(bmp())
    struct.pack_into("<" + pack, data, offset, value)
    path = tmp_path / "invalid.bmp"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("offset,value,message", [
    (4, 123, "ImproperImageHeader"), (8, 0, "ImproperImageHeader"),
    (76, 31, "ImproperImageHeader"), (80, 0, "ImageTypeNotSupported"),
    (84, 0x41414141, "ImageTypeNotSupported"), (112, 0x200, "ImproperImageHeader"),
])
def test_dds_invalid_header(run_cli, tmp_path, offset, value, message):
    data = bytearray(dds(bytes(16)))
    struct.pack_into("<I", data, offset, value)
    path = tmp_path / "invalid.dds"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("offset,value", [(128, 0), (132, 1), (140, 0), (128, 95)])
def test_dds_invalid_dx10(run_cli, tmp_path, offset, value):
    data = bytearray(dds(b"\x40" + bytes(15), dxgi=98))
    struct.pack_into("<I", data, offset, value)
    path = tmp_path / "invalid.dds"
    path.write_bytes(data)
    if offset == 140:
        # ReadDDSImage resets num_images to one after reading the DX10 array.
        assert ok(run_cli, "identify", "-format", "%w,%h", path).stdout == "4,4"
    else:
        reject(run_cli, path, "ImageTypeNotSupported")


@pytest.mark.parametrize("field,value,message", [
    (0, 0, "MemoryAllocationFailed"), (10, 0, "ImproperImageHeader"), (10, 5, "ImproperImageHeader"),
    (11, 3, "DataStorageTypeIsNotSupported"), (12, 1, "DataEncodingSchemeIsNotSupported"),
    (14, 3, "MapStorageTypeIsNotSupported"), (20, 3, "ColorspaceModelIsNotSupported"),
    (7, 2, "LocationTypeIsNotSupported"), (9, 2, "NumberOfImagesIsNotSupported"),
    (13, 2, "ColormapTypeNotSupported"),
])
def test_viff_invalid_header(run_cli, tmp_path, field, value, message):
    data = bytearray(viff())
    struct.pack_into(">I", data, 520 + field * 4, value)
    if field == 13:
        struct.pack_into(">I", data, 520 + 15 * 4, 1)
    path = tmp_path / "invalid.viff"
    path.write_bytes(data)
    reject(run_cli, path, message)


def sgi_header():
    return bytearray(struct.pack(">HBBHHHHIII", 474, 0, 1, 3, 2, 2, 3, 0, 255, 0) + b"SGI label\0".ljust(80, b"\0") + bytes(404) + bytes(12))


@pytest.mark.parametrize("offset,pack,value", [(0, "H", 0), (2, "B", 2), (3, "B", 0), (3, "B", 3), (4, "H", 0), (4, "H", 4), (10, "H", 0), (10, "H", 5), (104, "I", 1)])
def test_sgi_invalid_header(run_cli, tmp_path, offset, pack, value):
    data = sgi_header()
    struct.pack_into(">" + pack, data, offset, value)
    path = tmp_path / "invalid.sgi"
    path.write_bytes(data)
    reject(run_cli, path, "ImproperImageHeader")


@pytest.mark.parametrize("offset,value", [(2, 0), (2, 4), (2, 1), (16, 0), (16, 17), (16, 33)])
def test_tga_invalid_header(run_cli, tmp_path, offset, value):
    data = bytearray(struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, 2, 2, 24, 32) + bytes(12))
    data[offset] = value
    path = tmp_path / "invalid.tga"
    path.write_bytes(data)
    reject(run_cli, path, "ImproperImageHeader")


@pytest.mark.parametrize("offset,value,message", [(14, 262145, "ImproperImageHeader"), (18, 262145, "ImproperImageHeader"), (22, 2, "ColormapTypeNotSupported"), (22, 3, "ImproperImageHeader"), (26, 200, "DataStorageTypeIsNotSupported")])
def test_xcf_invalid_header(run_cli, tmp_path, offset, value, message):
    data = bytearray(xcf(version=4))
    struct.pack_into(">I", data, offset, value)
    path = tmp_path / "invalid.xcf"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("offset,pack,value,message", [(0, "I", 0, "ImproperImageHeader"), (9, "B", 0, "ImproperImageHeader"), (12, "H", 1, "EncryptedWPGImageFileNotSupported"), (10, "B", 3, "DataEncodingSchemeIsNotSupported")])
def test_wpg_invalid_header(run_cli, tmp_path, offset, pack, value, message):
    data = bytearray(wpg2())
    struct.pack_into("<" + pack, data, offset, value)
    path = tmp_path / "invalid.wpg"
    path.write_bytes(data)
    reject(run_cli, path, message)


@pytest.mark.parametrize("change", ["id=wrong", "columns=0", "rows=0", "depth=0", "depth=65", "number-channels=999", "number-meta-channels=999", "id=ImageMagick id=ImageMagick"])
def test_miff_invalid_header(run_cli, tmp_path, change):
    base = {"id": "ImageMagick", "class": "DirectClass", "colorspace": "sRGB", "columns": "2", "rows": "2", "depth": "8"}
    key, value = change.split("=", 1)
    base[key] = value
    path = tmp_path / "invalid.miff"
    path.write_bytes((" ".join(f"{k}={v}" for k, v in base.items()) + "\n:\x1a").encode() + bytes(12))
    reject(run_cli, path, "ImproperImageHeader")


@pytest.mark.parametrize("format", ["PSD", "XCF", "DDS", "BMP", "TGA", "PICT", "WPG", "SGI", "PCX", "MIFF", "MAT", "DCM", "VIFF"])
def test_empty_input_rejected(run_cli, tmp_path, format):
    path = tmp_path / "empty"
    path.write_bytes(b"")
    result = run_cli("identify", format + ":" + str(path))
    assert result.exit_code == 1
    assert ("NotAVIFFImage" if format == "VIFF" else "ImproperImageHeader") in result.stderr


@pytest.mark.parametrize("bits,planes", [(1, 1), (1, 4), (2, 1), (4, 1), (8, 1), (8, 3), (8, 4)])
@pytest.mark.parametrize("encoding", [0, 1])
@pytest.mark.parametrize("version", [2, 3, 5])
def test_pcx_packed_planes(run_cli, tmp_path, bits, planes, encoding, version):
    data = bytearray(struct.pack("<4B6H", 10, version, encoding, bits, 0, 0, 3, 1, 72, 96))
    data += bytes(48) + bytes([0, planes]) + struct.pack("<4H", 4, 1, 4, 2) + bytes(54)
    raw = bytes(4 * planes * 2)
    data += raw if encoding == 0 else bytes([0xc0 + len(raw), 0]) if len(raw) < 64 else b"\xff\0\xc1\0"
    data += bytes([12]) + bytes(768)
    path = tmp_path / "packed.pcx"
    path.write_bytes(data)
    # The one-bit reader treats a zero bit as white regardless of the palette.
    expected = 255 if bits == 1 and planes == 1 else 0
    assert pixels(run_cli, path, tmp_path) == bytes([expected]) * 24


@pytest.mark.parametrize("colors", [2, 16, 256])
def test_wpg1_writer_palette_and_rle(run_cli, tmp_path, colors):
    path = tmp_path / "written.wpg"
    ok(run_cli, "-size", "131x3", "gradient:black-white", "-colors", colors, "-type", "Palette", path)
    assert path.read_bytes()[:4] == b"\xffWPC"
    # The decoder requires width <= file size, even for highly compressed rows.
    reject(run_cli, path, "InsufficientImageDataInFile")
    path.write_bytes(path.read_bytes() + bytes(512))
    assert ok(run_cli, "identify", "-format", "%w,%h", path).stdout == "131,3"
    assert len(pixels(run_cli, path, tmp_path)) == 131 * 3 * 3
