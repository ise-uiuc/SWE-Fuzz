import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('part', ['path', 'query', 'fragment'])
def test_url_reencoding_exceeds_part_limit(run_cli, tmp_path, part):
    config = tmp_path / 'curl.conf'
    # Each UTF-8 octet needs three bytes when encoded. Paths are encoded
    # during connection setup; query and fragment are encoded when a
    # redirect parses the original URL with CURLU_URLENCODE.
    text = 'é' * 1500000
    suffix = {'path': '/' + text, 'query': '/?q=' + text,
              'fragment': '/#' + text}[part]
    with server([response(b'', '302 Found', ['Location: /end'])], expect=False) as (url, requests):
        config.write_text('url = "' + url + suffix + '"\n')
        result = cli(run_cli, '-L', '--request-target', '/fixed', '-K', str(config))
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) URL using bad/illegal format or missing URL\n')
    assert [r['line'] for r in requests] == ([] if part == 'path' else ['GET /fixed HTTP/1.1'])


def test_sigv4_canonical_request_method_exceeds_format_limit(run_cli, tmp_path):
    config = tmp_path / 'curl.conf'
    # Authentication is assembled before the one-MiB HTTP request buffer.
    # The canonical request has an independent 8,000,000-byte format cap.
    config.write_text('request = "' + 'M' * 8000000 + '"\n')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), '--aws-sigv4', 'aws:amz:r:s3',
                     '-u', 'KEY:SECRET', '-H', 'X-Amz-Date: 20250101T010203Z', url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')
