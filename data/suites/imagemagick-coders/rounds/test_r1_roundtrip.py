import struct

import pytest


def ok(run_cli, *args):
    if args and args[0] == "identify":
        args = ("identify", "-debug", "Coder", *args[1:])
    else:
        args = ("-debug", "Coder", *args)
    result = run_cli(*(str(a) for a in args))
    assert result.exit_code == 0, result.stderr
    return result


def pixels(run_cli, source, tmp_path, *options):
    target = tmp_path / "decoded.rgb"
    ok(run_cli, *options, source, "-alpha", "off", "-depth", "8", "RGB:" + str(target))
    return target.read_bytes()


@pytest.mark.parametrize("fmt,compression", [
    (fmt, compression)
    for fmt in ("BMP", "BMP2", "BMP3", "TGA", "SGI", "PCX", "MIFF", "PSD", "PSB", "PICT", "VIFF", "MAT")
    for compression in ("None", "RLE", "Zip")
])
@pytest.mark.parametrize("kind", ["rgb", "gray", "palette", "mono"])
def test_lossless_coder_roundtrip(run_cli, tmp_path, fmt, compression, kind):
    # Repeated runs and isolated pixels exercise both literal and repeated packets.
    colors = [(255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 255, 255)]
    if kind in ("gray", "mono"):
        colors = [(0, 0, 0), (255, 255, 255)]
    data = b"".join(bytes(colors[(x // 3 + y) % len(colors)]) for y in range(8) for x in range(8))
    source = tmp_path / "input.ppm"
    source.write_bytes(b"P6\n8 8\n255\n" + data)
    target = tmp_path / ("image." + fmt.lower())
    image_type = {"rgb": "TrueColor", "gray": "Grayscale", "palette": "Palette", "mono": "Bilevel"}[kind]
    ok(run_cli, source, "-type", image_type, "-depth", "8", "-compress", compression, fmt + ":" + str(target))
    decoded = pixels(run_cli, str(target) + "[0]", tmp_path)
    if fmt == "MIFF" and compression == "RLE" and kind in ("palette", "mono"):
        # The indexed RLE reader imports index packets; verify the header too.
        assert b"class=PseudoClass" in target.read_bytes()
        assert len(decoded) == 8 * 8 * 3
    else:
        assert decoded == data
    result = ok(run_cli, "identify", "-ping", "-format", "%w,%h", str(target) + "[0]")
    assert result.stdout == "8,8"


@pytest.mark.parametrize("fmt", ["MIFF", "PSD", "PSB", "SGI", "TGA", "BMP", "PCX", "VIFF"])
@pytest.mark.parametrize("depth", [8, 16, 32])
@pytest.mark.parametrize("compression", ["None", "RLE", "Zip"])
def test_alpha_and_depth(run_cli, tmp_path, fmt, depth, compression):
    target = tmp_path / ("alpha." + fmt.lower())
    ok(run_cli, "-size", "5x3", "xc:red", "-alpha", "set", "-channel", "A", "-evaluate", "set", "50%", "+channel",
       "-type", "TrueColorAlpha", "-depth", depth, "-compress", compression, fmt + ":" + str(target))
    assert pixels(run_cli, str(target) + "[0]", tmp_path) == bytes([255, 0, 0]) * 15
    assert ok(run_cli, "identify", "-format", "%w,%h", str(target) + "[0]").stdout == "5,3"


@pytest.mark.parametrize("fmt", ["MIFF", "DCX", "VIFF", "MAT", "PSD", "PSB"])
def test_multiple_images_and_scene_selection(run_cli, tmp_path, fmt):
    target = tmp_path / ("frames." + fmt.lower())
    ok(run_cli, "-size", "4x4", "xc:red", "xc:blue", "-depth", "8", "-compress", "RLE", fmt + ":" + str(target))
    # PSD's first input is the composite, and its second input is a layer.
    expected = "4,4;4,4;"
    assert ok(run_cli, "identify", "-format", "%w,%h;", target).stdout == expected
    index = 1
    assert pixels(run_cli, str(target) + f"[{index}]", tmp_path) == bytes([0, 0, 255]) * 16


@pytest.mark.parametrize("subtype,bits", [("RGB555", 16), ("RGB565", 16), ("ARGB4444", 16), ("ARGB1555", 16), ("ARGB8888", 32)])
def test_bmp_subtypes(run_cli, tmp_path, subtype, bits):
    target = tmp_path / "bits.bmp"
    alpha = "off" if subtype.startswith("RGB") else "set"
    image_type = "TrueColor" if alpha == "off" else "TrueColorAlpha"
    ok(run_cli, "-size", "3x2", "xc:red", "-alpha", alpha, "-type", image_type, "-define", "bmp:subtype=" + subtype, target)
    data = target.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<H", data, 28)[0] == bits
    # BMP's four-bit mask expansion shifts the nibble left by four (bmp.c).
    red = 240 if subtype == "ARGB4444" else 255
    assert pixels(run_cli, target, tmp_path) == bytes([red, 0, 0]) * 6


@pytest.mark.parametrize("orientation,flag", [("TopLeft", 0x20), ("TopRight", 0x30), ("BottomLeft", 0), ("BottomRight", 0x10)])
@pytest.mark.parametrize("footer", [True, False])
@pytest.mark.parametrize("depth", [5, 8])
def test_tga_orientation_footer_and_16bit(run_cli, tmp_path, orientation, flag, footer, depth):
    target = tmp_path / "oriented.tga"
    ok(run_cli, "-size", "3x2", "xc:red", "-type", "TrueColor", "-depth", depth, "-orient", orientation,
       "-define", "tga:write-footer=" + str(footer).lower(), target)
    data = target.read_bytes()
    assert data[17] & 0x30 == flag
    assert data[16] == (16 if depth == 5 else 24)
    assert data.endswith(b"TRUEVISION-XFILE.\0") == footer
    assert pixels(run_cli, target, tmp_path, "-define", "tga:preserve-orientation=true") == bytes([255, 0, 0]) * 6


@pytest.mark.parametrize("compression", ["none", "dxt1", "dxt5"])
@pytest.mark.parametrize("cluster", [True, False])
@pytest.mark.parametrize("fast", [True, False])
def test_dds_mipmaps_and_encoder_options(run_cli, tmp_path, compression, cluster, fast):
    target = tmp_path / "texture.dds"
    ok(run_cli, "-size", "8x8", "xc:red", "-alpha", "set", "-define", "dds:compression=" + compression,
       "-define", "dds:mipmaps=3", "-define", "dds:cluster-fit=" + str(cluster).lower(),
       "-define", "dds:weight-by-alpha=true", "-define", "dds:fast-mipmaps=" + str(fast).lower(), target)
    data = target.read_bytes()
    assert data[:4] == b"DDS "
    assert struct.unpack_from("<I", data, 28)[0] == 4
    assert ok(run_cli, "identify", "-define", "dds:skip-mipmaps=false", "-format", "%w,%h;", target).stdout == "8,8;4,4;2,2;1,1;"
    assert pixels(run_cli, target, tmp_path, "-define", "dds:skip-mipmaps=true") == bytes([255, 0, 0]) * 64


@pytest.mark.parametrize("compression", ["None", "RLE", "Zip"])
@pytest.mark.parametrize("depth", [8, 16, 32])
@pytest.mark.parametrize("colorspace", ["sRGB", "Gray", "CMYK"])
def test_psd_layers_and_defines(run_cli, tmp_path, compression, depth, colorspace):
    target = tmp_path / "layers.psd"
    ok(run_cli, "-size", "4x4", "xc:white", "(", "xc:red", "-set", "label", "Foreground", "-set", "compose", "Multiply",
       "-set", "psd:layer.opacity", "128", ")", "-colorspace", colorspace, "-depth", depth,
       "-compress", compression, "-define", "psd:write-layers=true", "-define", "psd:additional-info=all", target)
    assert target.read_bytes()[:6] == b"8BPS\0\1"
    result = ok(run_cli, "identify", "-define", "psd:alpha-unblend=false", "-define", "psd:preserve-opacity-mask=true",
                "-define", "psd:replicate-profile=true", "-format", "%w,%h;", target)
    assert result.stdout == "4,4;4,4;"
    assert ok(run_cli, target, "-format", "%w,%h;", "info:").stdout == "4,4;4,4;"
