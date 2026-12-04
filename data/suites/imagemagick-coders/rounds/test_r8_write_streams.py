"""Exercise CLI output streams whose downstream reader has closed the pipe."""
import os
import subprocess

import pytest


@pytest.mark.parametrize('fmt', ['BMP', 'BMP2', 'BMP3', 'TGA', 'SGI', 'PCX',
                                 'DCX', 'MIFF', 'VIFF', 'PICT', 'PSD', 'PSB', 'DDS', 'MAT'])
@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
@pytest.mark.parametrize('kind', ['TrueColor', 'TrueColorAlpha', 'Grayscale', 'Palette', 'Bilevel'])
def test_coder_reports_broken_output_pipe(run_cli, tmp_path, fmt, compression, kind):
    reader, writer = os.pipe()
    os.close(reader)
    env = dict(os.environ, MAGICK_TMPDIR=str(tmp_path))
    try:
        # Python ignores SIGPIPE. Preserve that disposition so fwrite can
        # report EPIPE and the coder can close its blob and return an error.
        result = subprocess.run(
            [str(run_cli.binary), '-debug', 'Coder', '-size', '257x257',
             'gradient:red-blue', '-alpha', 'set', '-type', kind,
             '-depth', '8', '-compress', compression,
             '-define', 'dds:mipmaps=0', fmt + ':-'],
            stdout=writer, stderr=subprocess.PIPE, text=True,
            env=env, cwd=tmp_path, timeout=30, restore_signals=False)
    finally:
        os.close(writer)
    assert result.returncode == 1
    expected = 'UnableToWriteBlob' if fmt in ('PCX', 'DCX', 'PICT', 'PSD', 'PSB') else 'UnableToWriteFile'
    assert expected in result.stderr
