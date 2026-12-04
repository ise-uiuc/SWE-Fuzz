import struct

import pytest

from test_r1_http import cli, response, server, tls_context


@pytest.mark.parametrize('mode', ['normal', 'http10', 'overflow', 'chunked', 'identity',
                                'digest', 'duplicate_digest', 'informational', 'not_modified'])
def test_local_dns_over_https_exercises_internal_http_request(run_cli, tls_context, mode):
    context, _ = tls_context
    query = (b'\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
             b'\x06origin\x04test\x00\x00\x01\x00\x01')
    answer = (b'\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00'
              + query[12:] + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4)
              + b'\x7f\x00\x00\x01')
    fails = mode in ('overflow', 'identity', 'digest', 'duplicate_digest', 'not_modified')
    if mode == 'normal':
        reply = response(answer, headers=['Content-Type: application/dns-message'])
    elif mode == 'informational':
        reply = b'HTTP/1.1 100 Continue\r\n\r\n' + response(answer)
    elif mode == 'not_modified':
        reply = response(b'', '304 Not Modified', ['Content-Length: nonsense'])
    elif mode in ('digest', 'duplicate_digest'):
        challenge = 'WWW-Authenticate: Digest realm="local", nonce="fixed", qop="auth"'
        headers = [challenge, challenge] if mode == 'duplicate_digest' else ['WWW-Authenticate: Digest nonsense']
        reply = response(answer, '401 Unauthorized', headers)
    elif mode == 'http10':
        reply = response(answer).replace(b'HTTP/1.1', b'HTTP/1.0')
    elif mode == 'overflow':
        reply = (b'HTTP/1.1 200 OK\r\nContent-Length: 9223372036854775808\r\n'
                 b'Connection: close\r\n\r\n' + answer)
    elif mode == 'identity':
        reply = response(answer, headers=['Transfer-Encoding: identity'])
    else:
        reply = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                 + f'{len(answer):x}\r\n'.encode() + answer
                 + b'\r\n0\r\nX-DNS: complete\r\n\r\n')
    with server([reply], tls=context) as (dns_url, dns_requests):
        with server([] if fails else [response(b'resolved')]) as (url, requests):
            result = cli(run_cli, '-4', '-v', '--trace-config', 'all',
                         '--doh-url', dns_url + '/dns-query', '--doh-insecure',
                         url.replace('127.0.0.1', 'origin.test'))
    if fails:
        assert (result.exit_code, result.stdout) == (6, ''), result.stderr
        assert 'Could not resolve host: origin.test' in result.stderr
        assert requests == []
    else:
        assert (result.exit_code, result.stdout) == (0, 'resolved'), result.stderr
        assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert dns_requests[0]['line'] == 'POST /dns-query HTTP/1.1'
    assert dns_requests[0]['headers']['content-type'] == ['application/dns-message']
    assert dns_requests[0]['body'] == query
    assert '[DoH]' in result.stderr
    if mode == 'overflow':
        assert 'Overflow Content-Length: value' in result.stderr
    elif mode == 'duplicate_digest':
        assert 'Ignoring duplicate digest auth header.' in result.stderr
    elif mode == 'digest':
        assert 'Digest authentication problem, ignoring.' in result.stderr
