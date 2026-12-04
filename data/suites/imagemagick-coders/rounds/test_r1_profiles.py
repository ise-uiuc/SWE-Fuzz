import struct
import zlib

import pytest

from test_r1_roundtrip import ok, pixels
from test_r1_rasters import bmp


@pytest.mark.parametrize("fmt", ["PSD", "PSB", "BMP", "MIFF"])
@pytest.mark.parametrize("intent", ["Saturation", "Relative", "Perceptual", "Absolute"])
def test_icc_profile_and_resolution(run_cli, tmp_path, fmt, intent):
    icc = bytearray(132)
    struct.pack_into(">I", icc, 0, 132)
    icc[8:12] = b"\x04\x30\0\0"
    icc[12:24] = b"mntrRGB XYZ "
    icc[36:40] = b"acsp"
    struct.pack_into(">3I", icc, 68, 0xF6D6, 0x10000, 0xD32D)
    profile = tmp_path / "test.icc"
    profile.write_bytes(icc)
    source = tmp_path / "profile-input.miff"
    source.write_bytes(b"id=ImageMagick class=DirectClass colorspace=sRGB columns=3 rows=2 depth=8 profile=icc\n:\x1a" + struct.pack(">I", len(icc)) + icc + bytes([255, 0, 0]) * 6)
    path = tmp_path / ("profile." + fmt.lower())
    ok(run_cli, source, "-type", "TrueColor", "-intent", intent,
       "-units", "PixelsPerCentimeter", "-density", "37x41", "-depth", "8", path)
    result = ok(run_cli, "identify", "-format", "%w,%h|%[profiles]", str(path) + "[0]")
    assert result.stdout == ("3,2|8bim,icc" if fmt in ("PSD", "PSB") else "3,2|icc")
    assert pixels(run_cli, str(path) + "[0]", tmp_path) == bytes([255, 0, 0]) * 6
    if fmt in ("PSD", "PSB"):
        rewritten = tmp_path / ("second." + fmt.lower())
        ok(run_cli, str(path) + "[0]", "-define", "psd:replicate-profile=true", rewritten)
        assert ok(run_cli, "identify", "-format", "%w,%h", str(rewritten) + "[0]").stdout == "3,2"


@pytest.mark.parametrize("depth", [8, 16, 32])
@pytest.mark.parametrize("alpha", [False, True])
def test_miff_handmade_palette(run_cli, tmp_path, depth, alpha):
    path = tmp_path / "palette.miff"
    unit = depth // 8
    header = f"id=ImageMagick class=PseudoClass colors=2 colorspace=sRGB columns=2 rows=2 depth={depth} matte={alpha} compression=None\n:\x1a".encode()
    colormap = bytes(3 * unit) + b"\xff" * unit + bytes(2 * unit)
    packet = (1).to_bytes(unit, "big") + (b"\xff" * unit if alpha else b"")
    path.write_bytes(header + colormap + packet * 4)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize("compression", ["None", "RLE", "Zip"])
@pytest.mark.parametrize("depth", [32, 64])
def test_miff_floating_quantum(run_cli, tmp_path, compression, depth):
    path = tmp_path / "float.miff"
    ok(run_cli, "-size", "3x2", "xc:red", "-depth", depth, "-define", "quantum:format=floating-point", "-compress", compression, path)
    assert b"quantum:format=floating-point" in path.read_bytes()
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 6


@pytest.mark.parametrize("bits", [16, 32, 64])
@pytest.mark.parametrize("topdown", [False, True])
def test_bmp_truecolor_storage(run_cli, tmp_path, bits, topdown):
    path = tmp_path / "truecolor.bmp"
    pixel = {16: b"\xff\x7f", 32: b"\xff" * 4, 64: b"\xff" * 8}[bits]
    path.write_bytes(bmp(bits, raster=pixel * 8, topdown=topdown))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 24


@pytest.mark.parametrize("fmt", ["TGA", "WPG", "SGI"])
def test_writer_dimension_limit(run_cli, tmp_path, fmt):
    path = tmp_path / "large"
    result = run_cli("-size", "65536x1", "xc:red", fmt + ":" + str(path))
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr


@pytest.mark.parametrize("compression", ["none", "dxt1", "dxt5"])
def test_dds_raw_payload(run_cli, tmp_path, compression):
    path = tmp_path / "raw.dds"
    ok(run_cli, "-size", "4x4", "xc:red", "-define", "dds:compression=" + compression, "-define", "dds:raw=true", path)
    expected = {"none": 48, "dxt1": 8, "dxt5": 16}[compression]
    assert len(path.read_bytes()) == expected
    if compression == "none":
        assert path.read_bytes() == b"\0\0\xff" * 16


def test_dds_mipmaps_from_image_list(run_cli, tmp_path):
    path = tmp_path / "levels.dds"
    ok(run_cli, "-size", "8x8", "xc:red", "-size", "4x4", "xc:blue", "-size", "2x2", "xc:white",
       "-define", "dds:mipmaps=fromlist", "-define", "dds:compression=none", path)
    assert struct.unpack_from("<I", path.read_bytes(), 28)[0] == 3
    assert ok(run_cli, "identify", "-define", "dds:skip-mipmaps=false", "-format", "%w,%h;", path).stdout == "8,8;4,4;2,2;"


def mat_matrix(kind="logical", pack="f", endian="<", dimensions=(4, 4)):
    u = lambda *v: struct.pack(endian + "I" * len(v), *v)
    element = lambda tag, payload: u(tag, len(payload)) + payload + bytes((-len(payload)) % 8)
    logical = kind == "logical"
    complex_values = kind == "complex"
    flags = (9 if logical else 7 if pack == "f" else 6) | (0x200 if logical else 0x800 if complex_values else 0)
    cell = 2 if logical else 7 if pack == "f" else 9
    name = struct.pack(endian + "HH", 1, 1) + b"M\0\0\0"
    count = 1
    for dimension in dimensions:
        count *= dimension
    raw = bytes([1]) * count if logical else struct.pack(endian + pack * count, *([0.0] * count))
    content = element(6, u(flags, 0)) + element(5, u(*dimensions)) + name + element(cell, raw)
    if complex_values:
        imaginary = [1.0, -1.0, 0.0, 0.5] * (count // 4)
        content += element(cell, struct.pack(endian + pack * count, *imaginary))
    header = b"MATLAB 5.0 MAT-file".ljust(124, b" ") + struct.pack(endian + "H", 0x100) + (b"IM" if endian == "<" else b"MI")
    return header + element(14, content)


@pytest.mark.parametrize("endian", ["<", ">"])
@pytest.mark.parametrize("compressed", [False, True])
def test_mat_logical_array(run_cli, tmp_path, endian, compressed):
    path = tmp_path / "logical.mat"
    data = mat_matrix(endian=endian)
    if compressed:
        content = zlib.compress(data[128:])
        data = data[:128] + struct.pack(endian + "II", 15, len(content)) + content
    path.write_bytes(data)
    # The compressed parser reads the flags element size as the class/flags.
    expected = 1 if compressed else 255
    assert pixels(run_cli, "MAT:" + str(path), tmp_path) == bytes([expected]) * 48


@pytest.mark.parametrize("pack", ["f", "d"])
@pytest.mark.parametrize("endian", ["<", ">"])
def test_mat_complex_array(run_cli, tmp_path, pack, endian):
    path = tmp_path / "complex.mat"
    path.write_bytes(mat_matrix("complex", pack, endian))
    assert ok(run_cli, "identify", "-format", "%w,%h", "MAT:" + str(path)).stdout == "4,4"
    assert len(pixels(run_cli, "MAT:" + str(path), tmp_path)) == 48


@pytest.mark.parametrize("dimensions,count", [((4, 4, 3), 1), ((4, 4, 3, 2), 2), ((4, 4, 1, 2), 2)])
def test_mat_multidimensional_frames(run_cli, tmp_path, dimensions, count):
    path = tmp_path / "array.mat"
    path.write_bytes(mat_matrix("numeric", dimensions=dimensions))
    assert ok(run_cli, "identify", "-format", "%w,%h;", "MAT:" + str(path)).stdout == "4,4;" * count
    # A four-dimensional single-band array imports the red plane into RGB.
    expected = bytes([0, 255, 255]) * 16 * count if dimensions[2] == 1 else bytes(48 * count)
    assert pixels(run_cli, "MAT:" + str(path), tmp_path) == expected


@pytest.mark.parametrize("raster", [b"\x86\xff\x86\xff", b"\x80\x0c", b"\x0c" + bytes([255]) * 12, b"\x86\xff\0\1"])
def test_wpg1_rle_token_variants(run_cli, tmp_path, raster):
    path = tmp_path / "tokens.wpg"
    header = struct.pack("<IIBBBBHH", 0x435057FF, 16, 1, 0x16, 1, 0, 0, 0)
    bitmap = struct.pack("<5H", 2, 2, 24, 470, 470) + raster
    path.write_bytes(header + bytes([0x0b, len(bitmap)]) + bitmap + bytes(256))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12
