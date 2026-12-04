import pytest

from test_r1_http import cli, server


@pytest.mark.parametrize('field', [
    'method', 'version', 'host', 'host_newline', 'cookie_start',
    'cookie_value', 'cookie_newline', 'content_length', 'content_type',
    'expect', 'connection_value', 'connection_newline', 'final_newline',
    'conditional', 'transfer_encoding',
    'engine_cookie_start', 'engine_cookie_value', 'engine_cookie_newline',
    'connection_second', 'connection_te', 'mime_content_type',
])
def test_http_request_buffer_limit_at_individual_fields(run_cli, tmp_path, field):
    # lib/http.c builds into DYN_HTTP_REQUEST (one MiB, including NUL).
    # Fill it exactly up to the chosen field, using a custom request target
    # so URL length and tool argument limits do not interfere.
    limit = 1024 * 1024
    config = tmp_path / 'curl.conf'
    options = ['-A', '', '-H', 'Host: h', '-H', 'Accept:']
    method = 'GET'
    already = b'Host: h\r\n'
    extra_config = ''
    if field == 'method':
        config.write_text('request = "' + 'M' * limit + '"\n')
    else:
        if field == 'version':
            fixed = b'GET '
        else:
            if field == 'mime_content_type':
                method = 'POST'
                options += ['-F', 'field=abc']
                # mime.h fixes the boundary at 24 dashes + 22 random chars.
                # Its spelling varies, but all framing lengths are fixed.
                boundary = b'-' * 46
                body = (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="field"\r\n\r\nabc\r\n--'
                        + boundary + b'--\r\n')
                already += f'Content-Length: {len(body)}\r\n'.encode()
            elif field in ('content_length', 'content_type', 'expect'):
                method = 'POST'
                options += ['-H', 'Content-Type:'] if field == 'content_length' else []
                payload = 'abc' if field != 'expect' else 'x' * (limit + 1)
                extra_config = 'data = "' + payload + '"\n'
                if field in ('content_type', 'expect'):
                    already += f'Content-Length: {len(payload)}\r\n'.encode()
                if field == 'expect':
                    already += b'Content-Type: application/x-www-form-urlencoded\r\n'
            elif 'cookie' in field:
                if field.startswith('engine'):
                    source = tmp_path / 'cookies'
                    source.write_text('h\tFALSE\t/\tFALSE\t0\ta\tb\n')
                    options += ['-b', str(source)]
                else:
                    options += ['-b', 'a=b']
                if field.endswith('cookie_value'):
                    already += b'Cookie: '
                elif field.endswith('cookie_newline'):
                    already += b'Cookie: a=b'
            elif field.startswith('connection'):
                options += ['-H', 'Connection: abc']
                if field == 'connection_newline':
                    already += b'Connection: abc'
                elif field == 'connection_second':
                    already += b'Connection: abc\r\n'
                    options += ['-H', 'Connection: second']
                elif field == 'connection_te':
                    options += ['--tr-encoding']
                    # TE is added earlier; appending its Connection token
                    # fails after the first user's value has filled the buf.
                    already += b'TE: gzip\r\nConnection: abc'
            elif field == 'conditional':
                options += ['-z', 'Wed, 21 Oct 2015 07:28:00 GMT']
            elif field == 'transfer_encoding':
                method = 'PUT'
                options += ['-T', '-', '-H', 'Expect:']
            if field == 'host':
                already = b''
            elif field == 'host_newline':
                already = b'Host: h'
            fixed = method.encode() + b'  HTTP/1.1\r\n' + already
        target_length = limit - 1 - len(fixed)
        config.write_text('request-target = "/' + 'a' * (target_length - 1) + '"\n' + extra_config)
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), *options, url + '/submit', stdin='payload')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (100, '', 'curl: (100) HTTP request too large\n')
