"""PSD layer validation and resource failures through the magick CLI."""

import struct

import pytest

from test_r1_metadata import masked_psd
from test_r2_psd import flat_psd
from test_r6_policy_limits import policy_env
from test_r10_layer_states import layers


def layer_psd(*, mode=3, header_channels=3, indices=(0, 1, 2),
              width=2, height=2, sizes=None, compression=0, clipping=0,
              flags=0, signature=b"8BIM"):
    """A small composite plus one layer with independently editable channels."""
    packets = [struct.pack(">H", compression) + bytes([255 if i == 0 else 0]) *
               (width * height) for i in indices]
    if sizes is None:
        sizes = list(map(len, packets))
    record = struct.pack(">4iH", 0, 0, height, width, len(indices))
    record += b"".join(struct.pack(">hI", i, n) for i, n in zip(indices, sizes))
    extra = bytes(8) + b"\x03RGB"
    record += signature + b"norm" + bytes([255, clipping, flags, 0])
    record += struct.pack(">I", len(extra)) + extra
    block = b"\0\1" + record + b"".join(packets)
    block += bytes(len(block) % 2)
    outer = struct.pack(">I", len(block)) + block + bytes(4)
    base = flat_psd(mode=mode, channels=header_channels, width=2, height=2,
                    colormap=bytes(768) if mode == 2 else b"")
    at = 34 + (768 if mode == 2 else 0)
    return base[:at] + struct.pack(">I", len(outer)) + outer + base[at + 4:]


def identify(run_cli, tmp_path, data, *options, env=None):
    source = tmp_path / "layer.psd"
    source.write_bytes(data)
    return run_cli("identify", "+ping", *options, "-format", "%w,%h:%l;",
                   str(source), env=env)


@pytest.mark.parametrize("size", [0, 1])
def test_channel_shorter_than_compression_word(run_cli, tmp_path, size):
    result = identify(run_cli, tmp_path, layer_psd(sizes=(size, 6, 6)))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


def test_indexed_layer_must_start_with_color_plane(run_cli, tmp_path):
    result = identify(run_cli, tmp_path,
                      layer_psd(mode=2, header_channels=1, indices=(-1, 0)))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


def test_alpha_does_not_replace_missing_rgb_plane(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, layer_psd(indices=(0, 1, -1)))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


def test_two_channel_multichannel_layer_needs_extra_alpha_plane(run_cli, tmp_path):
    # Multichannel with two header channels sets min_channels=2 but only
    # requires RedChannel in channel_type. Red+alpha reaches the count check.
    result = identify(run_cli, tmp_path,
                      layer_psd(mode=7, header_channels=2, indices=(0, -1)))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


def test_layer_meta_channels_exceed_pixel_channel_capacity(run_cli, tmp_path):
    # 56 layer channels minus two required channels reaches the 54-meta
    # channel ceiling in SetPixelMetaChannels, before channel data is read.
    result = identify(run_cli, tmp_path,
                      layer_psd(mode=7, header_channels=2, indices=(0,) * 56))
    assert result.exit_code == 1
    assert "MaximumChannelsExceeded" in result.stderr


def test_layer_count_exceeds_list_limit(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, layers([(2, 2), (2, 2)]),
                      "-limit", "list-length", "2")
    assert result.exit_code == 1
    assert "ListLengthExceedsLimit" in result.stderr
    assert "ReadPSDLayersInternal" in result.stderr


def test_layer_table_allocation_policy_without_debug(run_cli, tmp_path):
    raw = bytearray(masked_psd())
    struct.pack_into(">h", raw, 42, 32767)
    result = identify(run_cli, tmp_path, raw,
                      "-limit", "list-length", "unlimited",
                      env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert "MemoryAllocationFailed" in result.stderr
    assert "ReadPSDLayersInternal" in result.stderr
    assert "allocation of LayerInfo failed" not in result.stderr


@pytest.mark.parametrize("debug", [False, True])
def test_layer_clone_exceeds_width_limit(run_cli, tmp_path, debug):
    options = ("-debug", "Coder") if debug else ()
    result = identify(run_cli, tmp_path, layer_psd(width=3), *options,
                      "-limit", "width", "2")
    assert result.exit_code == 1
    assert "MemoryAllocationFailed" in result.stderr
    assert "ReadPSDLayersInternal" in result.stderr
    if debug:
        assert "allocation of image for layer 0 failed" in result.stderr


def test_hidden_clipped_layer_debug_metadata(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, layer_psd(clipping=1, flags=2),
                      "-debug", "Coder")
    assert (result.exit_code, result.stdout) == (0, "2,2:;2,2:RGB;"), result.stderr
    assert "clipping=true, flags=2, visible=false" in result.stderr


def test_additional_info_profile_policy_skips_unicode_name(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, masked_psd(),
                      env=policy_env(tmp_path, "max-profile-size", "4"))
    assert (result.exit_code, result.stdout) == (0, "2,2:;2,2:RGB;"), result.stderr
    assert "ProfileSizeExceedsLimit" in result.stderr


def test_empty_layer_truncated_during_channel_skip(run_cli, tmp_path):
    raw = layers([(0, 2)])
    # Three channel packets, global-mask length and composite comprise the
    # final 24 bytes. Retain the records but remove all of those bytes.
    result = identify(run_cli, tmp_path, raw[:-24])
    assert result.exit_code == 1
    assert "UnexpectedEndOfFile" in result.stderr
    assert "ReadPSDLayersInternal" in result.stderr


def test_layer_unsupported_compression_stops_layer_decode(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, layer_psd(compression=99))
    assert result.exit_code == 1
    assert "CompressionNotSupported" in result.stderr
    assert "UnableToDecompressImage" in result.stderr


@pytest.mark.parametrize("preserve", ["false", "true"])
def test_opacity_mask_cli_option(run_cli, tmp_path, preserve):
    result = identify(run_cli, tmp_path, masked_psd(), "-define",
                      "psd:preserve-opacity-mask=" + preserve)
    assert (result.exit_code, result.stdout) == (0, "2,2:;2,2:Layer;"), result.stderr


def test_invalid_layer_signature(run_cli, tmp_path):
    result = identify(run_cli, tmp_path, layer_psd(signature=b"FAIL"))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


def test_cli_progress_monitor_finishes_all_layers(run_cli, tmp_path):
    source = tmp_path / "monitored.psd"
    source.write_bytes(layers([(2, 2), (2, 2)]))
    result = run_cli("-monitor", str(source), "-format", "%w,%h;", "info:")
    assert (result.exit_code, result.stdout) == (0, "2,2;2,2;2,2;"), result.stderr
    assert "Load/Images/" in result.stderr
    assert "100% complete" in result.stderr
