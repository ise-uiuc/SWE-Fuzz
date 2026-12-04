import struct
import zlib

import pytest

from test_r1_roundtrip import ok, pixels
from test_r1_documents import dcm


@pytest.mark.parametrize("compression", ["None", "RLE", "Zip", "LZW", "BZip", "LZMA"])
@pytest.mark.parametrize("depth", [8, 16, 32, 64])
@pytest.mark.parametrize("space", ["sRGB", "Gray", "CMYK"])
def test_miff_metadata_and_numeric_formats(run_cli, tmp_path, compression, depth, space):
    path = tmp_path / "metadata.miff"
    ok(run_cli, "-size", "4x3", "xc:white", "-colorspace", space, "-depth", depth, "-compress", compression,
       "-endian", "LSB", "-units", "PixelsPerCentimeter", "-density", "37x41", "-page", "8x9+2+3",
       "-orient", "BottomRight", "-gravity", "SouthEast", "-dispose", "Previous", "-delay", "7x100", "-loop", "3",
       "-intent", "Perceptual", "-set", "comment", "curly {brace} and slash \\ text",
       "-set", "label", "Image label", "-set", "custom", "value with spaces", path)
    assert ok(run_cli, "identify", "-format", "%w,%h|%l|%[custom]|%[orientation]|%X,%Y", path).stdout == "4,3|Image label|value with spaces|BottomRight|+2,+3"
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 36


@pytest.mark.parametrize("invalid", [False, True])
def test_miff_header_keywords(run_cli, tmp_path, invalid):
    path = tmp_path / "keywords.miff"
    keywords = {
        "alpha-trait": "Undefined", "background-color": "red", "border-color": "blue", "blue-primary": "0.1",
        "channel-mask": "7ffffff", "compression": "None", "delay": "7", "dispose": "Previous", "endian": "LSB",
        "gamma": "1", "gravity": "Center", "green-primary": "0.2x0.3", "iterations": "2", "matte": "False", "mattecolor": "white",
        "number-channels": "3", "number-meta-channels": "0", "orientation": "TopRight", "page": "8x9+2+3",
        "pixel-intensity": "Rec709Luma", "quality": "77", "quantum-format": "Unsigned", "red-primary": "0.4",
        "rendering-intent": "Perceptual", "resolution": "72", "scene": "4", "ticks-per-second": "100", "tile-offset": "+1+2",
        "type": "TrueColor", "units": "PixelsPerInch", "version": "1.0", "white-point": "0.5x0.6",
    }
    enumerations = {"alpha-trait", "compression", "dispose", "endian", "gravity", "matte", "orientation", "pixel-intensity", "quantum-format", "rendering-intent", "type", "units"}
    if invalid:
        for key in enumerations:
            keywords[key] = "unrecognized"
    extra = " ".join(f"{k}={v}" for k, v in keywords.items())
    # Unknown properties exercise the fallback under each keyword prefix.
    extra += " " + " ".join(f"{ch}property={{text value}}" for ch in "abcdefghimopqrstuvwz")
    path.write_bytes(("id=ImageMagick class=DirectClass colorspace=sRGB columns=2 rows=2 depth=8 " + extra + " {escaped \\} comment}\n:\x1a").encode() + bytes([255, 0, 0]) * 4)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4
    assert ok(run_cli, "identify", "-format", "%[aproperty]|%[zproperty]", path).stdout == "text value|text value"


@pytest.mark.parametrize("depth", [8, 16, 32])
@pytest.mark.parametrize("compression", [0, 2, 3])
def test_psd_flat_raw_zip_and_prediction(run_cli, tmp_path, depth, compression):
    path = tmp_path / "flat.psd"
    channels = []
    for value in (1, 0, 0):
        if depth == 8:
            raw = bytes([255 * value]) * 4
        elif depth == 16:
            raw = struct.pack(">4H", *([65535 * value] * 4))
        else:
            raw = struct.pack(">4f", *([value] * 4))
        if compression == 3:
            # Prediction resets for every row of two samples.
            predicted = bytearray()
            for row in (raw[:len(raw) // 2], raw[len(raw) // 2:]):
                if depth == 32:
                    row = bytes(row[i + 4 * j] for i in range(4) for j in range(2))
                    predicted += bytes([row[0]]) + bytes((row[i] - row[i - 1]) % 256 for i in range(1, len(row)))
                elif depth == 16:
                    a, b = struct.unpack(">HH", row)
                    predicted += struct.pack(">HH", a, (b - a) % 65536)
                else:
                    predicted += bytes([row[0], (row[1] - row[0]) % 256])
            raw = predicted
        channels.append(bytes(raw))
    data = b"".join(channels)
    if compression:
        data = zlib.compress(data)
    header = b"8BPS" + struct.pack(">H", 1) + bytes(6) + struct.pack(">HIIHH", 3, 2, 2, depth, 3)
    path.write_bytes(header + bytes(12) + struct.pack(">H", compression) + data)
    if compression:
        result = run_cli(str(path), "null:")
        assert result.exit_code == 1
        assert "CompressionNotSupported" in result.stderr
        assert "InsufficientImageDataInFile" in result.stderr
        # ZIP and prediction are supported for individual layer channels.
        encoded = [struct.pack(">H", compression) + zlib.compress(raw) for raw in channels]
        record = struct.pack(">4IH", 0, 0, 2, 2, 3)
        for index, channel in enumerate(encoded):
            record += struct.pack(">hI", index, len(channel))
        extra = bytes(8) + b"\x03RGB"
        record += b"8BIMnorm\xff\0\0\0" + struct.pack(">I", len(extra)) + extra
        layer = struct.pack(">h", 1) + record + b"".join(encoded)
        layer += bytes(len(layer) % 2)
        outer = struct.pack(">I", len(layer)) + layer + bytes(4)
        composite = bytes(4 * 3 * (depth // 8))
        path.write_bytes(header + bytes(8) + struct.pack(">I", len(outer)) + outer + bytes(2) + composite)
        assert pixels(run_cli, str(path) + "[1]", tmp_path) == bytes([255, 0, 0]) * 4
    else:
        assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


def masked_psd(blend=b"norm", flags=0, opacity=255, mask_value=255):
    u = lambda *v: struct.pack(">" + "I" * len(v), *v)
    s = lambda *v: struct.pack(">" + "h" * len(v), *v)
    mask = u(0, 0, 2, 2) + bytes([0, flags]) + bytes(2)
    info = b"8BIMluni" + u(14) + u(5) + "Layer".encode("utf-16be")
    extra = u(len(mask)) + mask + u(0) + b"\x03RGB" + info
    record = u(0, 0, 2, 2) + s(4)
    for channel in (0, 1, 2, -2):
        record += s(channel) + u(6)
    record += b"8BIM" + blend + bytes([opacity, 0, 0, 0]) + u(len(extra)) + extra
    channel_data = b"".join(s(0) + bytes([v]) * 4 for v in (255, 0, 0, mask_value))
    layer = s(1) + record + channel_data
    layer += bytes(len(layer) % 2)
    outer = u(len(layer)) + layer + u(0)
    header = b"8BPS" + s(1) + bytes(6) + s(3) + u(2, 2) + s(8, 3)
    return header + u(0, 0, len(outer)) + outer + s(0) + bytes([255]) * 4 + bytes(8)


@pytest.mark.parametrize("blend", [b"norm", b"mul ", b"diss", b"diff", b"dark", b"lite", b"hue ", b"sat ", b"colr", b"lum ", b"scrn", b"over", b"hLit", b"sLit", b"smud", b"div ", b"idiv", b"lbrn", b"lddg", b"lLit", b"vLit", b"pLit", b"hMix", b"????"])
@pytest.mark.parametrize("flags,preserve", [(0, True), (2, False), (1, True)])
def test_psd_opacity_mask_and_blend_modes(run_cli, tmp_path, blend, flags, preserve):
    path = tmp_path / "mask.psd"
    path.write_bytes(masked_psd(blend, flags, 128, 255))
    options = ("-define", "psd:preserve-opacity-mask=" + str(preserve).lower())
    assert ok(run_cli, "identify", *options, "-format", "%w,%h;", path).stdout == "2,2;2,2;"
    assert pixels(run_cli, str(path) + "[1]", tmp_path, *options) == bytes([255, 0, 0]) * 4
    output = tmp_path / "rewritten.psd"
    ok(run_cli, *options, path, "-define", "psd:additional-info=selective", output)
    assert ok(run_cli, "identify", "-format", "%w,%h;", output).stdout == "2,2;2,2;"


@pytest.mark.parametrize("literal", [False, True])
@pytest.mark.parametrize("offset_table", [False, True])
def test_dicom_rle_encapsulation(run_cli, tmp_path, literal, offset_table):
    data = dcm(extra=True)
    data = data.replace(b"1.2.840.10008.1.2.1", b"1.2.840.10008.1.2.5")
    pixel_tag = data.index(b"\xe0\x7f\x10\0")
    data = data[:pixel_tag] + b"\xe0\x7f\x10\0OB\0\0\xff\xff\xff\xff"
    item = lambda payload: struct.pack("<HHI", 0xfffe, 0xe000, len(payload)) + payload
    data += item(struct.pack("<I", 0) if offset_table else b"")
    packets = b"\x03\xff\xff\xff\xff\0" if literal else b"\xfd\xff"
    segment = struct.pack("<16I", 1, 64, *([0] * 14)) + packets
    data += item(segment) + struct.pack("<HHI", 0xfffe, 0xe0dd, 0) + bytes(16)
    path = tmp_path / "rle.dcm"
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize("cluster", [False, True])
@pytest.mark.parametrize("alpha", [False, True])
@pytest.mark.parametrize("weight", [False, True])
def test_dds_multicolor_fit(run_cli, tmp_path, cluster, alpha, weight):
    path = tmp_path / "fit.dds"
    ok(run_cli, "-size", "9x7", "gradient:red-blue", "-alpha", "set" if alpha else "off",
       "-channel", "A", "-evaluate", "set", "60%", "+channel", "-define", "dds:mipmaps=0",
       "-define", "dds:compression=" + ("dxt5" if alpha else "dxt1"), "-define", "dds:weight-by-alpha=" + str(weight).lower(),
       "-define", "dds:cluster-fit=" + str(cluster).lower(), path)
    data = path.read_bytes()
    assert data[84:88] == (b"DXT5" if alpha else b"DXT1")
    assert len(data) == 128 + 3 * 2 * (16 if alpha else 8)
    assert ok(run_cli, "identify", "-format", "%w,%h", path).stdout == "9,7"
