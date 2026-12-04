import struct

import pytest

from test_r1_http import cli, response, server, tls_context


@pytest.mark.parametrize('diagnostics', [False, True])
@pytest.mark.parametrize('mode', ['no_length', 'http10_keepalive', 'overflow', 'identity',
                                  'digest', 'duplicate_digest', 'chunked'])
def test_doh_response_parsing_with_feature_diagnostics(run_cli, tls_context, mode, diagnostics):
    context, _ = tls_context
    query = (b'\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
             b'\x06origin\x04test\x00\x00\x01\x00\x01')
    answer = (b'\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00' + query[12:]
              + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + b'\x7f\x00\x00\x01')
    messages = {'no_length': 'no chunk, no close, no size. Assume close to signal end',
                'http10_keepalive': 'HTTP/1.0 connection set to keep alive',
                'overflow': 'Overflow Content-Length: value',
                'identity': 'HTTP/1.1 transfer-encoding without chunks',
                'digest': 'Digest authentication problem, ignoring.',
                'duplicate_digest': 'Ignoring duplicate digest auth header.',
                'chunked': 'http_chunked, chunk start of'}
    if mode == 'no_length':
        reply = b'HTTP/1.1 200 OK\r\nContent-Type: application/dns-message\r\n\r\n' + answer
    elif mode == 'http10_keepalive':
        reply = (f'HTTP/1.0 200 OK\r\nContent-Length: {len(answer)}\r\nConnection: keep-alive\r\n\r\n'.encode() + answer)
    elif mode == 'overflow':
        reply = b'HTTP/1.1 200 OK\r\nContent-Length: 9223372036854775808\r\nConnection: close\r\n\r\n' + answer
    elif mode == 'identity':
        reply = response(answer, headers=['Transfer-Encoding: identity'])
    elif mode == 'digest':
        reply = response(answer, '401 Unauthorized', ['WWW-Authenticate: Digest nonsense'])
    elif mode == 'duplicate_digest':
        header = 'WWW-Authenticate: Digest realm="local", nonce="fixed", qop="auth"'
        reply = response(answer, '401 Unauthorized', [header, header])
    else:
        reply = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                 + f'{len(answer):x}\r\n'.encode() + answer + b'\r\n0\r\nX-DNS: end\r\n\r\n')
    fails = mode in ('no_length', 'overflow', 'identity', 'digest', 'duplicate_digest')
    with server([reply], tls=context) as (dns_url, dns_requests):
        with server([] if fails else [response(b'resolved')]) as (url, requests):
            result = cli(run_cli, '-4', '-v', '--trace-config', 'all' if diagnostics else 'all,-doh',
                         '--doh-url', dns_url + '/dns-query', '--doh-insecure',
                         url.replace('127.0.0.1', 'origin.test'))
    assert (result.exit_code, result.stdout) == ((6, '') if fails else (0, 'resolved')), result.stderr
    if fails:
        assert 'Could not resolve host: origin.test' in result.stderr
        assert requests == []
    else:
        assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert dns_requests[0]['line'] == 'POST /dns-query HTTP/1.1'
    assert dns_requests[0]['body'] == query
    assert (messages[mode] in result.stderr) == diagnostics
