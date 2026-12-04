import subprocess

from test_r1_http import Nginx


def test_server_overrides_core_output_and_cache_file_options(tmp_path):
    (tmp_path / 'file.txt').write_bytes(b'configured output')
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      if_modified_since off; max_ranges 0;
      read_ahead 4k; directio off; directio_alignment 1024;
      send_timeout 2s; send_lowat 0; reset_timedout_connection on;
      msie_padding off; log_not_found off; log_subrequest on;
      chunked_transfer_encoding off; etag off;
      open_file_cache max=8; open_file_cache_valid 1s;
      open_file_cache_min_uses 2; open_file_cache_events on;
      location / { return 200 root; }
      location = /file.txt { }
    }''')
    result = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert result.returncode == 0
    assert b'test is successful' in result.stderr
    assert n.conf.read_bytes() in result.stdout
    with n:
        code, h, body = n.request('/file.txt')
        assert (code, h['content-length'], body) == (200, '17', b'configured output')
        assert 'etag' not in h
        # Both inherited policies override the request's condition and range.
        assert n.request('/file.txt', headers={'Range': 'bytes=0-1',
                         'If-Modified-Since': h['last-modified']})[::2] == (200, b'configured output')
