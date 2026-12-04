import struct

import pytest

from test_r1_edges import pcx_image
from test_r1_roundtrip import ok


@pytest.mark.parametrize('pages', [1023, 1024])
def test_dcx_full_page_directory(run_cli, tmp_path, pages):
    frame = pcx_image(bits=8, planes=3, width=1, height=1)
    directory = [4100] * pages + [0] * (1024 - pages)
    path = tmp_path / 'many-pages.dcx'
    path.write_bytes(struct.pack('<1025I', 987654321, *directory) + frame)
    result = ok(run_cli, 'identify', '+ping', '-limit', 'list-length', '2048',
                '-format', '%w,%h,%s;', str(path))
    # ReadPCXImage's loop is id=1; id<1024, hence at most 1023 decoded frames.
    # Without a zero terminator it allocates an empty final image before exit.
    expected = ''.join(f'1,1,{i};' for i in range(1023))
    assert result.stdout == expected + ('0,0,1023;' if pages == 1024 else '')
