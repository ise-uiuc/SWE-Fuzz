import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('protocol', ['ipfs', 'ipns'])
@pytest.mark.parametrize('gateway,path,effective,target', [
    ('http://example.test', '', 'http://example.test:80/PROTOCOL/cid', 'http://example.test/PROTOCOL/cid'),
    ('http://example.test/gw/', '/', 'http://example.test:80/gw/PROTOCOL/cid', 'http://example.test/gw/PROTOCOL/cid'),
    ('http://example.test/gw', '/a/../b?x=1#part', 'http://example.test:80/gw/PROTOCOL/cid/b?x=1#part', 'http://example.test/gw/PROTOCOL/cid/b?x=1'),
    ('http://127.1:8080/gw', '/%2f..%2foutside', 'http://127.0.0.1:8080/gw/PROTOCOL/cid/%2F..%2Foutside', 'http://127.0.0.1:8080/gw/PROTOCOL/cid/%2F..%2Foutside'),
    ('http://0x7f000001:8080', '/%00%7f', 'http://127.0.0.1:8080/PROTOCOL/cid/%00%7F', 'http://127.0.0.1:8080/PROTOCOL/cid/%00%7F'),
    ('http://local%68ost:8080', '/file', 'http://localhost:8080/PROTOCOL/cid/file', 'http://localhost:8080/PROTOCOL/cid/file'),
    ('http://example.test:0', '/file', 'http://example.test:0/PROTOCOL/cid/file', 'http://example.test:0/PROTOCOL/cid/file'),
    ('http://example.test/gw?', '?a=b', 'http://example.test:80/gw/PROTOCOL/cid?a=b', 'http://example.test/gw/PROTOCOL/cid?a=b'),
    ('ftp://example.test/gw', '/file', 'ftp://example.test:21/gw/PROTOCOL/cid/file', 'ftp://example.test/gw/PROTOCOL/cid/file'),
])
def test_ipfs_gateway_rewrites_url_parts(run_cli, protocol, gateway, path, effective, target):
    effective = effective.replace('PROTOCOL', protocol)
    target = target.replace('PROTOCOL', protocol)
    # A loopback forward proxy lets us inspect the rewritten URL without
    # contacting a real gateway, including IPv6 and FTP authorities.
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '-g', '--noproxy', '', '-x', proxy, '--ipfs-gateway', gateway,
                     '-w', '|%{url_effective}', f'{protocol}://cid' + path)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + effective, '')
    assert requests[0]['line'] == f'GET {target} HTTP/1.1'


@pytest.mark.parametrize('gateway', ['http://example.test/?x=1', 'http://example.test/?x=', 'file:///gateway',
                                     'http://[::1]:8080/base', 'http://[fe80::1%25lo]:8080'])
def test_ipfs_gateway_unsupported_parts(run_cli, gateway):
    result = cli(run_cli, '--ipfs-gateway', gateway, 'ipfs://cid/file')
    assert (result.exit_code, result.stdout) == (3, '')
    assert 'curl: malformed target URL\n' in result.stderr


@pytest.mark.parametrize('source', ['environment', 'file'])
def test_ipfs_gateway_detection_uses_tmp_path(run_cli, tmp_path, source):
    with server([response()]) as (url, requests):
        if source == 'file':
            (tmp_path / 'gateway').write_text(url + '/base\r\nignored\n')
            env = {'IPFS_PATH': str(tmp_path)}
        else:
            env = {'IPFS_GATEWAY': url + '/base', 'IPFS_PATH': str(tmp_path)}
        result = cli(run_cli, 'ipfs://cid/file?x=%2f', env=env)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET /base/ipfs/cid/file?x=%2f HTTP/1.1'
