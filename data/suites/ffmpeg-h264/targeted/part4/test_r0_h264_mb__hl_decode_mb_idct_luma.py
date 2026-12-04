"""Check H.264 luma reconstruction through ffmpeg and exact raw-video output.

The requested bypass edges are the three SIMPLE=1 inline copies, where
!SIMPLE makes transform_bypass false. Lossless streams exercise the two
complex copies instead; the ordinary cases exercise the simple copies and
confirm that their inverse-transform paths preserve the expected samples.
See unreachable.md for the check blocking each requested branch.
"""
import pytest

from test_r5_h264_reconstruction import test_lossless_i16_directional_dc as _directional
from test_r1_h264_final_reconstruction import test_inter_residual_reconstruction as _inter
from test_r0 import test_cabac_intra16_all_444_planes as _intra444
from test_r1_h264_residual import test_cavlc_dc_lossless as _dc
from test_r1_h264_intra_modes import test_intra16_chroma_prediction as _ordinary_intra


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (3, 8), (3, 10)])
@pytest.mark.parametrize("direction", [0, 1])
@pytest.mark.parametrize("profile", [100, 244])
def test_i16_directional_lossless_pixels(run_cli, tmp_path, chroma, depth, direction, profile):
    _directional(run_cli, tmp_path, chroma, depth, direction, profile)


@pytest.mark.parametrize("depth", [8, 10])
@pytest.mark.parametrize("ac,dc", [(False, False), (False, True), (True, False), (True, True)])
def test_i16_three_plane_residual_pixels(run_cli, tmp_path, depth, ac, dc):
    _intra444(run_cli, tmp_path, depth, ac, dc)


@pytest.mark.parametrize("depth", [8, 10])
def test_i16_subsampled_sparse_dc_pixels(run_cli, tmp_path, depth):
    _dc(run_cli, tmp_path, depth, {0: 1, 3: -1})


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (3, 8), (3, 10)])
@pytest.mark.parametrize("block", [4, 8])
@pytest.mark.parametrize("coding", ["cavlc", "cabac"])
def test_inter_lossless_sparse_residual_pixels(run_cli, tmp_path, chroma, depth, block, coding):
    _inter(run_cli, tmp_path, coding, block, True, chroma, depth)


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (3, 8)])
def test_simple_i16_uses_inverse_transform(run_cli, tmp_path, chroma, depth):
    _ordinary_intra(run_cli, tmp_path, chroma, depth, 3, 2)


@pytest.mark.parametrize("chroma,depth", [(1, 8), (1, 10), (3, 8)])
@pytest.mark.parametrize("block", [4, 8])
def test_simple_inter_uses_inverse_transform(run_cli, tmp_path, chroma, depth, block):
    _inter(run_cli, tmp_path, "cavlc", block, False, chroma, depth)
