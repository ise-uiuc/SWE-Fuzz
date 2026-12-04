import struct

import pytest

from test_r1_http import cli, response, server, tls_context


@pytest.mark.parametrize('diagnostics', [False, True])
@pytest.mark.parametrize('mode', ['leftover', 'bad_end', 'too_large'])
def test_doh_chunked_response_limits_and_diagnostics(run_cli, tls_context, mode, diagnostics):
    context, _ = tls_context
    query = (b'\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
             b'\x06origin\x04test\x00\x00\x01\x00\x01')
    answer = (b'\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00' + query[12:]
              + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + b'\x7f\x00\x00\x01')
    if mode == 'too_large':
        # DYN_DOH_RESPONSE is 3000 bytes, including its terminating NUL.
        # More than one write-buffer of data forces failure during decoding.
        chunk = b'4e20\r\n' + b'x' * 20000 + b'\r\n0\r\n\r\n'
        message = 'Failed reading the chunked-encoded stream'
    else:
        chunk = f'{len(answer):x}\r\n'.encode() + answer + b'\r\n0\r\n'
        if mode == 'leftover':
            chunk += b'\r\nextra'
            message = 'Leftovers after chunking: 5 bytes'
        else:
            chunk += b'\rX'
            message = 'http_chunk error, expected 0x0a, seeing 0x88x'
    reply = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n' + chunk
    fails = mode != 'leftover'
    with server([reply], tls=context) as (dns_url, dns_requests):
        with server([] if fails else [response(b'resolved')]) as (url, requests):
            result = cli(run_cli, '-4', '-v', '--trace-config', 'all' if diagnostics else 'all,-doh',
                         '--doh-url', dns_url + '/dns-query', '--doh-insecure',
                         url.replace('127.0.0.1', 'origin.test'))
    assert (result.exit_code, result.stdout) == ((6, '') if fails else (0, 'resolved'))
    if fails:
        assert 'Could not resolve host: origin.test' in result.stderr
        assert requests == []
    else:
        assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert dns_requests[0]['line'] == 'POST /dns-query HTTP/1.1'
    assert dns_requests[0]['body'] == query
    assert (message in result.stderr) == diagnostics
