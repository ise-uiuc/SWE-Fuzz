import hashlib
import http.client
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('tag_size', [0, 128, 129])
@pytest.mark.parametrize('vary', ['', 'X-Variant'])
def test_revalidation_preserves_vary_and_etag_storage_boundaries(tmp_path, tag_size, vary):
    stale = [False]
    tag = '"' + 't' * (tag_size - 2) + '"' if tag_size else ''
    headers = [('Vary', vary)] if vary else []
    if tag:
        headers.append(('ETag', tag))
    with origin(lambda *a: response(b'', 304) if stale[0] else
                response(b'original', headers=headers)) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on; add_header X-Cache $upstream_cache_status;
              }} }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            code, fields, body = n.request('/object', headers={'X-Variant': 'one'})
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        file.write_bytes(data)
        stale[0] = True
        with server() as n:
            for expected in ['REVALIDATED', 'HIT']:
                code, fields, body = n.request('/object', headers={'X-Variant': 'one'})
                assert (code, fields['x-cache'], body) == (200, expected, b'original')
                assert fields.get('etag', '') == tag
                assert fields.get('vary', '') == vary
        assert len(records) == 2
        assert records[1][2].get('if-none-match', '') == (tag if tag_size <= 128 else '')
    updated = file.read_bytes()
    assert updated[58] == (tag_size if tag_size <= 128 else 0)
    assert updated[187] == len(vary)
    assert struct.unpack_from('@l', updated, 8)[0] > 1


def test_no_cache_predicate_failure_closes_connection_and_does_not_store(tmp_path):
    from test_r13_memory import limited
    from test_r14_allocations import large_maps

    expansion = '$large' * 8
    with origin(lambda *a: response(b'origin')) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_no_cache "{expansion}"; }} }}''',
          http=large_maps() + f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/object')
        assert len(records) == 1
    assert list((tmp_path / 'cache').iterdir()) == []
    assert 'malloc(268435456) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('silent', [False, True])
def test_incorrect_secondary_vary_hash_refetches_instead_of_recursing(tmp_path, silent):
    with origin(lambda m, u, h, b: response(h['x-variant'].encode(),
                                         headers=[('Vary', 'X-Variant')])) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            for variant in ['one', 'two']:
                code, fields, body = n.request('/object', headers={'X-Variant': variant})
                assert (code, fields['x-cache'], body) == (200, 'MISS', variant.encode())
        main = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        secondary, = [p for p in main.parent.iterdir() if p != main]
        data = bytearray(secondary.read_bytes())
        # The variant digest follows the fixed 128-byte Vary storage.
        data[316:332] = b'\x00' * 16
        secondary.write_bytes(data)
        n = server()
        if silent:
            from test_r15_diagnostics import quiet
            quiet(n)
        with n:
            for cache in ['MISS', 'MISS']:
                code, fields, body = n.request('/object', headers={'X-Variant': 'two'})
                assert (code, fields['x-cache'], body) == (200, cache, b'two')
        assert len(records) == 4
        expected_digest = hashlib.md5(hashlib.md5(b'/object').digest() + b'x-variant:two\r\n').digest()
        assert secondary.read_bytes()[316:332] == expected_digest
        assert secondary.read_bytes().endswith(b'\r\n\r\ntwo')
    if silent:
        assert 'incorrect vary hash' not in (tmp_path / 'error.log').read_text()
    else:
        assert f'cache file "{secondary}" has incorrect vary hash' in (tmp_path / 'error.log').read_text()
