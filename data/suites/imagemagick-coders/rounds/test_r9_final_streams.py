"""Native coder failures surfaced by ordinary CLI streams and limits."""
import os
import subprocess

import pytest

from test_r1_edges import pict_stream
from test_r2_pict import shorts


@pytest.mark.parametrize('limit', ['width', 'height'])
def test_pict_clip_rectangle_exceeds_resource_limit(run_cli, tmp_path, limit):
    rect = shorts(0, 0, 100 if limit == 'height' else 2,
                  100 if limit == 'width' else 4)
    source = tmp_path / 'clip.pict'
    source.write_bytes(pict_stream(1, shorts(10) + rect))
    result = run_cli('identify', '+ping', '-limit', limit, '10',
                     'PICT:' + str(source))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


@pytest.mark.parametrize('kind', ['Bilevel', 'Palette', 'TrueColor'])
def test_wpg_writer_closed_output_pipe(run_cli, tmp_path, kind):
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(
            [str(run_cli.binary), '-size', '257x257', 'gradient:red-blue',
             '-type', kind, '-depth', '8', 'WPG:-'],
            stdout=writer, stderr=subprocess.PIPE, text=True,
            cwd=tmp_path, env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
            timeout=30, restore_signals=False)
    finally:
        os.close(writer)
    assert result.returncode == 1
    assert 'UnableToWriteFile' in result.stderr
