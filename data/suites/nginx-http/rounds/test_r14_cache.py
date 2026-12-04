import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('change', [
    'deleted', 'replaced', 'size', 'version', 'modified', 'crc',
    'header_start', 'body_start', 'symlink_loop', 'permission',
])
def test_revalidation_does_not_overwrite_a_changed_cache_file(tmp_path, change):
    file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
    revalidating = [False]
    changed = []

    def reply(*args):
        if not revalidating[0]:
            return response(b'original', headers=[
                ('ETag', '"original"'),
                ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT'),
            ])
        data = bytearray(file.read_bytes())
        # This callback runs after nginx has opened and read the stale entry,
        # but before its 304 response causes update_header to reopen the path.
        if change == 'deleted':
            file.unlink()
        elif change == 'replaced':
            replacement = file.with_name('replacement')
            replacement.write_bytes(data)
            replacement.replace(file)
        elif change == 'size':
            data.extend(b'extra')
            file.write_bytes(data)
        elif change == 'symlink_loop':
            file.unlink()
            file.symlink_to(file.name)
        elif change == 'permission':
            file.chmod(0)
        else:
            fmt, offset = {
                'version': ('@N', 0), 'modified': ('@l', 32),
                'crc': ('@I', 48), 'header_start': ('@H', 54),
                'body_start': ('@H', 56),
            }[change]
            value = struct.unpack_from(fmt, data, offset)[0]
            struct.pack_into(fmt, data, offset, value + 1)
            file.write_bytes(data)
        changed.append(bytes(data))
        return response(b'', 304)

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'original')
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        file.write_bytes(data)
        revalidating[0] = True
        try:
            with server() as n:
                code, fields, body = n.request('/object')
                assert (code, fields['x-cache'], body) == (200, 'REVALIDATED', b'original')
        finally:
            if change == 'permission':
                file.chmod(0o600)
        assert len(records) == 2
        assert records[1][2]['if-none-match'] == '"original"'
        assert records[1][2]['if-modified-since'] == 'Wed, 21 Oct 2015 07:28:00 GMT'
    if change == 'deleted':
        assert not file.exists()
    elif change == 'symlink_loop':
        assert file.is_symlink()
        assert 'failed (40: Too many levels of symbolic links)' in (tmp_path / 'error.log').read_text()
    else:
        assert file.read_bytes() == changed[0]
        if change == 'permission':
            assert 'failed (13: Permission denied)' in (tmp_path / 'error.log').read_text()
