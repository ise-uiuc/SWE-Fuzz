"""Intra prediction at every edge, with and without slice-boundary filtering."""
import pytest

from test_r1_h264_syntax import decode, flat_frame, header, nal, pcm, pps, sps
from test_r1_h264_intra_modes import modes


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("layout", ["frame", "fields", "mbaff_frame", "mbaff_field", "mbaff_mixed"])
@pytest.mark.parametrize("block", [4, 8])
@pytest.mark.parametrize("filter_mode", [0, 2])
def test_intra_dc_at_all_picture_and_slice_edges(run_cli, tmp_path, chroma, depth,
                                                layout, block, filter_mode):
    aff = layout.startswith("mbaff")
    fields = layout == "fields"
    interlaced = aff or fields
    width, height = 3, 3
    stream = sps(width=width, height=height, chroma=chroma, depth=depth,
                 frame_only=not interlaced, mbaff=aff) + pps(transform=block == 8)
    for parity in (0, 1) if fields else (None,):
        # A slice per MB row (pair row in MBAFF). Filtering mode 2 must
        # avoid exchanging borders with a macroblock in another slice.
        for row in range(height):
            count = width * (2 if aff else 1)
            b = header(frame_only=not interlaced, field=parity, poc=parity or 0,
                       first=row*width, deblock=filter_mode)
            for mb in range(count):
                if aff and mb % 2 == 0:
                    b.u(layout == "mbaff_field" or
                        layout == "mbaff_mixed" and (row+mb//2) % 2 == 0)
                b.ue(0)
                if block == 8:
                    b.u(1)
                b.s += "1" * (4 if block == 8 else 16)
                if chroma != 3:
                    b.ue(0)
                b.ue(1 if chroma == 3 else 3)  # Intra CBP zero.
            stream += nal(5, b.bytes())
    expected = flat_frame(48, 96 if interlaced else 48, chroma, depth)
    r = decode(run_cli, tmp_path, stream, expected,
               ("-err_detect", "explode", "-threads", "1"))
    assert r.stderr == ""


@pytest.mark.parametrize("chroma,depth", [(c, d) for c in (1, 2, 3) for d in (8, 10)])
@pytest.mark.parametrize("mode", [3, 7])
@pytest.mark.parametrize("target", [3, 5, 8])
def test_nonlossless_directional_intra_at_side_edges(run_cli, tmp_path, chroma, depth, mode, target):
    stream = sps(width=3, height=3, chroma=chroma, depth=depth) + pps()
    b = header(deblock=0)
    for mb in range(9):
        if mb != target:
            pcm(b, chroma=chroma, depth=depth)
            continue
        b.ue(0)
        modes(b, mode)
        if chroma != 3:
            b.ue(0)
        b.ue(1 if chroma == 3 else 3)
    stream += nal(5, b.bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(48, 48, chroma, depth),
               ("-err_detect", "explode"))
    assert r.stderr == ""
